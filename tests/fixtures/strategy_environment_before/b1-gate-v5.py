"""B1 gate v5 decisions for the shared backtest engine."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any

import pandas as pd

from app.backtest.costs import TradeCost
from app.backtest.data import DataRequirements
from app.backtest.orders import ExecutionPolicy
from app.backtest.strategy import DecisionStrategy
from app.market.scope import AssetRef, AssetType


KEY = "b1-gate-v5"
LABEL = "B1 闸门 v5"
_DEFAULTS: dict[str, Any] = {
    "max_positions": 3,
    "hold_days": 999,
    "min_gain": 3.0,
    "stop_loss": 10.0,
    "exclude_st": True,
    "big_vol_mult": 2.0,
    "big_drop": 0.0,
    "white_trim": True,
    "readd_on_signal": True,
    "shadow_exit": True,
    "shadow_bear_trim": 0.6667,
    "shadow_vol_mult": 2.0,
    "shadow_range_min": 6.0,
    "shadow_shadow_min": 2.0,
    "shadow_body_ratio": 0.45,
    "shadow_high_ratio": 0.97,
    "entry_threshold": 4.0,
    "entry_floor": 2.0,
    "amv_stop": -2.3,
    "two_day_exit": 3.4,
    "two_day_floor": 1.5,
    "mv_min": 0.0,
    "mv_max": 1e9,
    "ma_window": 10,
    "seed": 42,
    "cost_bps": 2.0,
    "cost_model": "real",
    "amv_liquidate": True,
    "amv_fast_ma": 0,
    "amv_exit_mode": "full",
    "amv_trim_ma": 10,
    # Close is the historical default: D close decision fills at D+1 close.
    "amv_exit_timing": "close",
    # Preserves the broad legacy `flag and exits[i]` override for every AMV exit.
    "amv_crash_same_day": False,
}
_RETIRED = {
    "initial_cash": "initial capital is an engine run setting",
    "amv_path": "AMV is declared through portable DataRequirements",
    "calendar_path": "AMV calendar is declared through portable DataRequirements",
}
_BOOK = "main"


@dataclass
class _PositionRules:
    entry_date: str
    slot_quantity: float
    reached: bool = False
    stop_pending: bool = False
    below_yellow: int = 0
    below_white: int = 0
    below_ma5: int = 0
    shadow_mode: str | None = None
    shadow_stage: int = 0
    rearm: bool = False


class B1GateV5DecisionStrategy(DecisionStrategy):
    key = KEY
    label = LABEL
    execution_param_keys = ("cost_bps", "cost_model")
    default_params = _DEFAULTS

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        supplied = dict(params or {})
        retired = sorted(set(supplied) & _RETIRED.keys())
        if retired:
            key = retired[0]
            raise ValueError(f"{key} is retired: {_RETIRED[key]}")
        unknown = sorted(set(supplied) - self.default_params.keys())
        if unknown:
            raise ValueError(f"unsupported B1 v5 parameters: {', '.join(unknown)}")
        super().__init__(supplied)
        if self.params["amv_exit_timing"] not in {"open", "close"}:
            raise ValueError("amv_exit_timing must be 'open' or 'close'")
        if not isinstance(self.params["amv_crash_same_day"], bool):
            raise ValueError("amv_crash_same_day must be a boolean; true affects every AMV exit signal")
        if self.param_int("max_positions", 3) <= 0:
            raise ValueError("max_positions must be positive")
        if self.param_int("hold_days", 999) < 0:
            raise ValueError("hold_days must be nonnegative")
        if self.param_int("ma_window", 10) <= 0:
            raise ValueError("ma_window must be positive")
        if self.param_float("cost_bps", 2.0) < 0:
            raise ValueError("cost_bps must be nonnegative")
        if self.param("cost_model", "real") not in {"real", "flat"}:
            raise ValueError("cost_model must be 'real' or 'flat'")
        if self.param("amv_exit_mode", "full") not in {"full", "trim"}:
            raise ValueError("amv_exit_mode must be 'full' or 'trim'")
        if not 0.0 <= self.param_float("shadow_bear_trim", 0.6667) <= 1.0:
            raise ValueError("shadow_bear_trim must be between 0 and 1")

        self._positions: dict[str, _PositionRules] = {}
        self._pending_entries: dict[str, str] = {}
        self._pending_sales: dict[str, dict[str, Any]] = {}
        self._pending_readds: dict[str, str] = {}
        self._terminal_orders: set[str] = set()
        self._gate_open = False
        self._fast_trimmed = False

    def requirements(self) -> DataRequirements:
        features = ["daily_basic"]
        if self.params["exclude_st"]:
            features.append("st_status")
        if self.params["mv_min"] > 0 or self.params["mv_max"] < 1e9:
            features.append("circ_mv")
        return DataRequirements(
            universe="all_a",
            price_source="warehouse",
            warmup_bars=max(120, self.param_int("ma_window", 10)),
            series=("amv",),
            features=tuple(features),
            selection="b1",
        )

    def execution_policy(self) -> ExecutionPolicy:
        if self.params["cost_model"] == "real":
            cost = TradeCost(
                commission_bps=0.0,
                min_commission=0.0,
                stamp_duty_bps=0.0,
                slippage_bps=0.0,
                lot_size=100,
                allow_fractional=False,
            )
            fees = (("20000101", 0.9, 10.9), ("20230828", 0.9, 5.9))
        else:
            cost = TradeCost(
                commission_bps=self.param_float("cost_bps", 2.0),
                min_commission=0.0,
                stamp_duty_bps=0.0,
                slippage_bps=0.0,
                lot_size=100,
                allow_fractional=False,
            )
            fees = ()
        return ExecutionPolicy(cost=cost, fee_schedule=fees, settlement="T1", terminal="mark")

    def on_order(self, ctx: Any, order: Any) -> None:
        order_id = order.order_id
        if order.status == "filled":
            self._terminal_orders.add(order_id)
            return
        if order.status in {"canceled", "rejected", "expired"}:
            self._pending_entries.pop(order_id, None)
            self._pending_sales.pop(order_id, None)
            self._pending_readds.pop(order_id, None)
            self._terminal_orders.discard(order_id)

    def on_fill(self, ctx: Any, fill: Any) -> None:
        order_id = getattr(fill, "order_id", None)
        rules = self._positions.get(fill.asset)
        if fill.side == "buy":
            if fill.reason == "b1_readd":
                if rules is not None and fill.position_after >= rules.slot_quantity - 1e-9:
                    rules.rearm = False
            elif rules is None:
                self._positions[fill.asset] = _PositionRules(fill.trade_date, fill.quantity)
            else:
                rules.slot_quantity += fill.quantity
        else:
            action = self._pending_sales.get(order_id)
            if action is not None and not action["applied"]:
                self._apply_sale_transitions(fill, action["transitions"])
                action["applied"] = True
            if fill.position_after <= 1e-9:
                self._positions.pop(fill.asset, None)

        if order_id in self._terminal_orders:
            self._terminal_orders.discard(order_id)
            self._pending_entries.pop(order_id, None)
            self._pending_sales.pop(order_id, None)
            self._pending_readds.pop(order_id, None)

        if fill.side == "sell" and fill.position_after > 1e-9:
            self._maybe_readd_after_trim(ctx, fill)

    def _apply_sale_transitions(self, fill: Any, transitions: dict[str, bool]) -> None:
        rules = self._positions.get(fill.asset)
        if rules is not None:
            if transitions.get("shadow_stage_1"):
                rules.shadow_stage = max(rules.shadow_stage, 1)
            if transitions.get("shadow_stage_2"):
                rules.shadow_stage = max(rules.shadow_stage, 2)
            if transitions.get("white_trim"):
                rules.below_white = 0
                rules.rearm = True
        if transitions.get("amv_fast"):
            self._fast_trimmed = True

    def _maybe_readd_after_trim(self, ctx: Any, fill: Any) -> None:
        if not self.params["readd_on_signal"] or "white_trim" not in fill.reason.split("+"):
            return
        today_codes = {
            str(row.get("code"))
            for row in ctx.selection("b1")
            if row.get("code")
        }
        self._queue_readd(ctx, fill.asset, fill.position_after, today_codes)

    def on_bar(self, ctx: Any) -> None:
        amv = ctx.series("amv")
        entry_signal, amv_exit = _gate_signal(amv, self.params)
        if amv_exit is not None:
            self._gate_open = False
        elif entry_signal:
            self._gate_open = True

        if not self._gate_open:
            for order_id in tuple(self._pending_entries):
                ctx.cancel_order(order_id)

        positions = {position.asset: position for position in ctx.positions(_BOOK)}
        if not positions:
            self._fast_trimmed = False

        full_exits: dict[str, str] = {}
        full_exit_timing: dict[str, str] = {}
        full_exit_transitions: dict[str, dict[str, bool]] = {}
        partial_sales: dict[str, list[dict[str, Any]]] = {}

        current_amv = float(amv.iloc[-1]) if len(amv) else float("nan")
        fast_ma = self.param_int("amv_fast_ma", 0)
        if positions and fast_ma > 0 and len(amv) >= fast_ma:
            fast_level = float(amv.iloc[-fast_ma:].mean())
            if current_amv >= fast_level:
                self._fast_trimmed = False
            elif not self._fast_trimmed and not self._has_pending_sale_reason("amv_fast"):
                for key, position in positions.items():
                    quantity = _amv_half_trim(position.quantity)
                    if quantity:
                        partial_sales.setdefault(key, []).append(
                            {
                                "quantity": quantity,
                                "reason": "amv_fast",
                                "timing": "same_close",
                                "transitions": {"amv_fast": True},
                            }
                        )

        if amv_exit is not None and self.params["amv_liquidate"]:
            if self.params["amv_crash_same_day"]:
                # Compatibility with the archived `flag and exits[i]` predicate:
                # every AMV exit reason, including MA break, is same-close.
                for key in positions:
                    full_exits[key] = amv_exit
            elif self.params["amv_exit_mode"] == "full":
                for key in positions:
                    full_exits[key] = amv_exit
            else:
                current_pct = _pct_change(amv)
                if current_pct <= self.param_float("amv_stop", -2.3):
                    for key in positions:
                        full_exits[key] = "amv_stop"
                elif _below_average(amv, self.param_int("amv_trim_ma", 10)):
                    for key, position in positions.items():
                        scheduled = sum(
                            item["quantity"] for item in partial_sales.get(key, [])
                        )
                        remaining = max(0.0, position.quantity - scheduled)
                        quantity = _amv_half_trim(remaining) if remaining else 0.0
                        if quantity:
                            partial_sales.setdefault(key, []).append(
                                {
                                    "quantity": quantity,
                                    "reason": "amv_trim",
                                    "timing": "same_close" if self.params["amv_crash_same_day"] else "next_close",
                                    "transitions": {},
                                }
                            )

        for key, position in positions.items():
            if key in full_exits:
                continue
            asset = AssetRef.parse(key)
            history = ctx.history(asset)
            if history.empty or str(history.iloc[-1]["trade_date"]) != ctx.trade_date:
                continue
            rules = self._positions.get(key)
            if rules is None:
                rules = _PositionRules(position.entry_date, position.quantity)
                self._positions[key] = rules
            frame = _indicators(history)
            row = frame.iloc[-1]
            price = _number(row.get("close"))
            if price is None or price <= 0:
                continue
            current_quantity = position.quantity
            sells = partial_sales.setdefault(key, [])
            projected_quantity = max(0.0, current_quantity - sum(item["quantity"] for item in sells))
            entry_price = position.entry_price
            cumulative = (price / entry_price - 1.0) * 100.0 if entry_price > 0 else 0.0
            if not rules.reached and cumulative >= self.param_float("min_gain", 3.0):
                rules.reached = True

            why: str | None = None
            stop_loss = self.param_float("stop_loss", 10.0)
            if stop_loss > 0 and cumulative <= -abs(stop_loss):
                if rules.stop_pending:
                    why = "stop_loss"
                else:
                    rules.stop_pending = True
            elif rules.stop_pending:
                rules.stop_pending = False

            volume = _number(row.get("volume"))
            volume_ma5 = _number(row.get("volume_ma5"))
            daily_pct = _number(row.get("pct"))
            if (
                why is None
                and self.param_float("big_drop", 0.0) < 0
                and volume is not None
                and volume_ma5 is not None
                and volume_ma5 > 0
                and volume >= self.param_float("big_vol_mult", 2.0) * volume_ma5
                and daily_pct is not None
                and daily_pct <= self.param_float("big_drop", 0.0)
            ):
                why = "big_drop"

            if why is None and self.params["shadow_exit"] and rules.shadow_mode is None:
                mode = _shadow_mode(frame, self.params)
                if mode is not None:
                    rules.shadow_mode = mode
            if why is None and rules.shadow_mode == "bear" and rules.shadow_stage == 0:
                quantity = _fractional_lot(
                    projected_quantity, self.param_float("shadow_bear_trim", 0.6667)
                )
                if quantity:
                    sells.append(
                        {
                            "quantity": quantity,
                            "reason": "shadow_bear",
                            "timing": "same_close",
                            "transitions": {"shadow_stage_2": True},
                        }
                    )
                    projected_quantity = max(0.0, projected_quantity - quantity)

            ma5 = _number(row.get("ma5"))
            white = _number(row.get("white"))
            yellow = _number(row.get("yellow"))
            rules.below_ma5 = rules.below_ma5 + 1 if ma5 is not None and price < ma5 else 0
            rules.below_white = rules.below_white + 1 if white is not None and price < white else 0
            rules.below_yellow = rules.below_yellow + 1 if yellow is not None and price < yellow else 0

            if why is None and rules.shadow_mode == "bull" and rules.shadow_stage == 0 and rules.below_ma5 >= 2:
                quantity = _fractional_lot(projected_quantity, 1.0 / 3.0)
                if quantity:
                    sells.append(
                        {
                            "quantity": quantity,
                            "reason": "shadow_bull_ma5",
                            "timing": "same_close",
                            "transitions": {"shadow_stage_1": True},
                        }
                    )
                    projected_quantity = max(0.0, projected_quantity - quantity)

            if why is None and self.params["white_trim"] and rules.below_white >= 2 and projected_quantity > 0:
                quantity = _slot_trim_quantity(rules.slot_quantity, projected_quantity)
                if quantity:
                    sells.append(
                        {
                            "quantity": quantity,
                            "reason": "white_trim",
                            "timing": "same_close",
                            "transitions": {"white_trim": True},
                        }
                    )
                    projected_quantity = max(0.0, projected_quantity - quantity)

            if why is None and rules.below_yellow >= 2:
                why = "ma_break"
            if (
                why is None
                and not rules.reached
                and _held_days(ctx, rules.entry_date) >= self.param_int("hold_days", 999)
                and cumulative < self.param_float("min_gain", 3.0)
            ):
                why = "hold_3d"

            if why is not None:
                full_exits[key] = why

        for key, sells in partial_sales.items():
            position = positions.get(key)
            if position is None or key in full_exits:
                continue
            groups: dict[str, list[dict[str, Any]]] = {}
            for item in sells:
                if item["quantity"] > 0:
                    groups.setdefault(item["timing"], []).append(item)
            for timing, group in groups.items():
                if sum(item["quantity"] for item in group) >= position.quantity - 1e-9:
                    full_exits[key] = "+".join(dict.fromkeys(item["reason"] for item in group))
                    full_exit_timing[key] = timing
                    full_exit_transitions[key] = _merge_transitions(group)
                    break

        for key, reason in full_exits.items():
            timing = full_exit_timing.get(key, self._full_exit_timing(reason, amv_exit))
            self._cancel_pending_partial_sales(ctx, key)
            self._submit_sale(
                ctx,
                key,
                reason,
                timing,
                transitions=full_exit_transitions.get(key, {}),
                allow_after_cancel_requested=True,
            )

        for key, sells in partial_sales.items():
            if key in full_exits:
                continue
            existing = positions.get(key)
            if existing is None:
                continue
            groups = {}
            for item in sells:
                if item["quantity"] > 0:
                    groups.setdefault(item["timing"], []).append(item)
            for timing, group in groups.items():
                quantity = min(existing.quantity, sum(item["quantity"] for item in group))
                if quantity <= 0:
                    continue
                reasons = list(dict.fromkeys(item["reason"] for item in group))
                reason = reasons[0] if len(reasons) == 1 else "+".join(reasons)
                self._submit_sale(
                    ctx,
                    key,
                    reason,
                    timing,
                    quantity=quantity,
                    transitions=_merge_transitions(group),
                )

        selection = ctx.selection("b1")
        today = sorted(
            ((str(row["code"]), float(row.get("score", 0.0))) for row in selection if row.get("code")),
            key=lambda item: (-item[1], item[0]),
        )
        today_codes = {code for code, _ in today}

        if self.params["readd_on_signal"]:
            for key, position in positions.items():
                if key not in full_exits and not self._has_pending_sale(key):
                    self._queue_readd(ctx, key, position.quantity, today_codes)

        if not self._gate_open:
            return

        max_positions = self.param_int("max_positions", 3)
        occupied_positions = set(positions) | set(self._pending_entries.values())
        free = max_positions - len(occupied_positions)
        if free <= 0:
            return
        candidates: list[tuple[str, str]] = []
        for code, _score in today:
            key = AssetRef(asset_type=AssetType.STOCK, code=code).key
            if key in occupied_positions:
                continue
            frame = ctx.history(key)
            if frame.empty or str(frame.iloc[-1]["trade_date"]) != ctx.trade_date:
                continue
            row = _indicators(frame).iloc[-1]
            price = _number(row.get("close"))
            volume = _number(row.get("volume"))
            pct = _number(row.get("pct"))
            if price is None or price <= 0 or volume is None or volume <= 0:
                continue
            if pct is not None and pct >= 9.8:
                continue
            if self.params["exclude_st"]:
                status = ctx.feature("st_status", key)
                if status and bool(status.get("is_st")):
                    continue
            if self.params["mv_min"] > 0 or self.params["mv_max"] < 1e9:
                market_value = ctx.feature("circ_mv", key)
                if market_value is None or str(market_value.get("trade_date")) != ctx.trade_date:
                    continue
                value = _number(market_value.get("circ_mv_yi"))
                if value is None or value < self.param_float("mv_min", 0.0) or value > self.param_float("mv_max", 1e9):
                    continue
            candidates.append((key, code))

        if not candidates:
            return
        rng = random.Random(f"{self.param_int('seed', 42)}:{ctx.trade_date}")
        picked = rng.sample(candidates, k=min(free, len(candidates)))
        for key, _code in picked:
            order_id = ctx.buy(
                key,
                weight=1.0 / max_positions,
                book_id=_BOOK,
                reason="b1_entry",
                timing="same_close",
                tif="DAY",
            )
            self._pending_entries[order_id] = key

    def _full_exit_timing(self, reason: str, amv_exit: str | None) -> str:
        if reason in {"amv_ma_break", "amv_stop", "amv_two_day"}:
            if self.params["amv_crash_same_day"] and amv_exit is not None:
                return "same_close"
            return "next_open" if self.params["amv_exit_timing"] == "open" else "next_close"
        return "same_close"

    def _has_pending_sale(
        self,
        asset: str,
        timing: str | None = None,
        *,
        include_cancel_requested: bool = True,
    ) -> bool:
        return any(
            item["asset"] == asset
            and (timing is None or item["timing"] == timing)
            and (include_cancel_requested or not item.get("cancel_requested", False))
            for item in self._pending_sales.values()
        )

    def _has_pending_sale_reason(self, reason: str) -> bool:
        return any(reason in item["reason"].split("+") for item in self._pending_sales.values())

    def _submit_sale(
        self,
        ctx: Any,
        asset: str,
        reason: str,
        timing: str,
        *,
        quantity: float | None = None,
        transitions: dict[str, bool] | None = None,
        allow_after_cancel_requested: bool = False,
    ) -> str | None:
        if self._has_pending_sale(
            asset,
            timing,
            include_cancel_requested=not allow_after_cancel_requested,
        ):
            return None
        order_id = ctx.sell(
            asset,
            quantity=quantity,
            book_id=_BOOK,
            reason=reason,
            timing=timing,
            tif="DAY",
        )
        self._pending_sales[order_id] = {
            "asset": asset,
            "reason": reason,
            "timing": timing,
            "transitions": dict(transitions or {}),
            "applied": False,
        }
        return order_id

    def _cancel_pending_partial_sales(self, ctx: Any, asset: str) -> None:
        partial_reasons = {"amv_fast", "amv_trim", "white_trim", "shadow_bear", "shadow_bull_ma5"}
        for order_id, item in tuple(self._pending_sales.items()):
            if item["asset"] == asset and partial_reasons.intersection(item["reason"].split("+")):
                if not item.get("cancel_requested", False):
                    item["cancel_requested"] = True
                    ctx.cancel_order(order_id)

    def _queue_readd(self, ctx: Any, asset: str, quantity: float, today_codes: set[str]) -> None:
        rules = self._positions.get(asset)
        if rules is None or not rules.rearm or asset in self._pending_readds.values():
            return
        if AssetRef.parse(asset).code not in today_codes:
            return
        needed = math.floor(max(0.0, rules.slot_quantity - quantity) / 100.0) * 100.0
        if needed < 100.0:
            return
        order_id = ctx.buy(
            asset,
            quantity=needed,
            book_id=_BOOK,
            reason="b1_readd",
            timing="same_close",
            tif="DAY",
        )
        self._pending_readds[order_id] = asset


def _gate_signal(amv: pd.Series, params: dict[str, Any]) -> tuple[bool, str | None]:
    if len(amv) < 2:
        return False, None
    current = float(amv.iloc[-1])
    previous = float(amv.iloc[-2])
    if not math.isfinite(current) or not math.isfinite(previous) or previous <= 0:
        return False, None
    pct = (current / previous - 1.0) * 100.0
    previous_pct = 0.0
    if len(amv) >= 3 and float(amv.iloc[-3]) > 0:
        previous_pct = (previous / float(amv.iloc[-3]) - 1.0) * 100.0
    entry = pct >= float(params["entry_threshold"]) or (
        pct + previous_pct >= float(params["entry_threshold"])
        and pct >= float(params["entry_floor"])
    )
    if len(amv) >= int(params["ma_window"]):
        ma = float(amv.iloc[-int(params["ma_window"]):].mean())
        if current < ma:
            return entry, "amv_ma_break"
    if pct <= float(params["amv_stop"]):
        return entry, "amv_stop"
    if (
        float(params["two_day_exit"]) > 0
        and float(params["two_day_floor"]) > 0
        and pct + previous_pct <= -float(params["two_day_exit"])
        and pct <= -float(params["two_day_floor"])
    ):
        return entry, "amv_two_day"
    return entry, None


def _pct_change(series: pd.Series) -> float:
    if len(series) < 2:
        return 0.0
    previous = float(series.iloc[-2])
    current = float(series.iloc[-1])
    return (current / previous - 1.0) * 100.0 if previous else 0.0


def _below_average(series: pd.Series, window: int) -> bool:
    if window <= 0 or len(series) < window:
        return False
    return float(series.iloc[-1]) < float(series.iloc[-window:].mean())


def _indicators(history: pd.DataFrame) -> pd.DataFrame:
    frame = history.copy()
    for name in ("open", "high", "low", "close", "volume"):
        if name not in frame.columns:
            frame[name] = float("nan")
        frame[name] = pd.to_numeric(frame[name], errors="coerce")
    close = frame["close"]
    frame["ma5"] = close.rolling(5, min_periods=5).mean()
    ma10 = close.rolling(10, min_periods=10).mean()
    ma20 = close.rolling(20, min_periods=20).mean()
    ma60 = close.rolling(60, min_periods=60).mean()
    frame["yellow"] = (frame["ma5"] + ma10 + ma20 + ma60) / 4.0
    frame["white"] = close.ewm(span=10, adjust=False).mean().ewm(span=10, adjust=False).mean()
    frame["volume_ma5"] = frame["volume"].rolling(5, min_periods=5).mean()
    frame["volume_ma20"] = frame["volume"].rolling(20, min_periods=20).mean()
    frame["high60"] = frame["high"].rolling(60, min_periods=60).max()
    frame["pct"] = close.pct_change() * 100.0
    return frame


def _shadow_mode(frame: pd.DataFrame, params: dict[str, Any]) -> str | None:
    row = frame.iloc[-1]
    if len(frame) < 2:
        return None
    values = [
        _number(row.get("high")),
        _number(row.get("low")),
        _number(row.get("open")),
        _number(row.get("close")),
        _number(row.get("volume")),
        _number(row.get("volume_ma20")),
        _number(row.get("high60")),
        _number(frame.iloc[-2].get("close")),
    ]
    if any(value is None or value <= 0 for value in values):
        return None
    high, low, open_price, close, volume, volume_ma20, high60, previous = values
    if volume < float(params["shadow_vol_mult"]) * volume_ma20:
        return None
    if high < float(params["shadow_high_ratio"]) * high60:
        return None
    span = (high - low) / previous * 100.0
    upper = (high - max(close, open_price)) / previous * 100.0
    lower = (min(close, open_price) - low) / previous * 100.0
    body = abs(close - open_price) / previous * 100.0
    if (
        span < float(params["shadow_range_min"])
        or upper < float(params["shadow_shadow_min"])
        or lower < float(params["shadow_shadow_min"])
        or (span > 0 and body / span > float(params["shadow_body_ratio"]))
    ):
        return None
    return "bull" if close > open_price else "bear"


def _fractional_lot(quantity: float, fraction: float) -> float:
    amount = math.floor(quantity * fraction / 100.0) * 100.0
    if amount < 100.0 or amount >= quantity:
        return quantity
    return amount


def _amv_half_trim(quantity: float) -> float:
    amount = math.floor(quantity * 0.5 / 100.0) * 100.0
    return amount if amount >= 100.0 and amount < quantity else 0.0


def _slot_trim_quantity(slot_quantity: float, current_quantity: float) -> float:
    amount = math.floor(slot_quantity / 3.0 / 100.0) * 100.0
    if amount < 100.0 or amount >= current_quantity:
        return current_quantity
    return amount


def _held_days(ctx: Any, entry_date: str) -> int:
    series = ctx.series("amv")
    dates = [str(value) for value in series.index]
    return sum(entry_date < value <= ctx.trade_date for value in dates)


def _number(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _merge_transitions(items: list[dict[str, Any]]) -> dict[str, bool]:
    merged: dict[str, bool] = {}
    for item in items:
        for name, enabled in item["transitions"].items():
            merged[name] = merged.get(name, False) or bool(enabled)
    return merged


__all__ = ["B1GateV5DecisionStrategy"]
