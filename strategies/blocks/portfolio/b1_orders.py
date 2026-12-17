"""B1 的委托和持仓状态。按成交反馈更新减仓、补仓资格和实际手数。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


_BOOK = "main"


@dataclass
class SalePlan:
    full: dict[str, str] = field(default_factory=dict)
    partial: dict[str, list[dict]] = field(default_factory=dict)


@dataclass
class PositionRules:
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


class B1Orders:
    def __init__(self):
        self.positions: dict[str, PositionRules] = {}
        self.pending_entries: dict[str, str] = {}
        self.pending_sales: dict[str, dict[str, Any]] = {}
        self.pending_readds: dict[str, str] = {}
        self.last_sell_dates: dict[str, str] = {}
        self._terminal_orders: set[str] = set()
        self.reduced_entries: dict[str, float] = {}
        self.fast_trimmed = False

    def start_day(self, ctx, is_open):
        self.last_sell_dates = {
            asset: sell_date
            for asset, sell_date in self.last_sell_dates.items()
            if sell_date >= ctx.trade_date
        }
        if not is_open:
            for order_id in tuple(self.pending_entries):
                ctx.cancel_order(order_id)
            for order_id in tuple(self.pending_readds):
                ctx.cancel_order(order_id)

    def on_order(self, order: Any) -> None:
        order_id = order.order_id
        if order.status == "filled":
            self._terminal_orders.add(order_id)
            return
        if order.status in {"canceled", "rejected", "expired"}:
            self.pending_entries.pop(order_id, None)
            self.pending_sales.pop(order_id, None)
            self.pending_readds.pop(order_id, None)
            self._terminal_orders.discard(order_id)

    def on_fill(self, fill: Any, opening_size: float) -> None:
        order_id = getattr(fill, "order_id", None)
        rules = self.positions.get(fill.asset)
        if fill.side == "buy":
            if fill.reason == "b1_readd":
                if rules is not None and fill.position_after >= rules.slot_quantity - 1e-9:
                    rules.rearm = False
            elif rules is None:
                self.positions[fill.asset] = PositionRules(fill.trade_date, fill.quantity)
            else:
                rules.slot_quantity += fill.quantity
            if fill.reason == "b1_half":
                self.reduced_entries[fill.asset] = opening_size
            elif fill.reason == "b1_restore":
                self.reduced_entries.pop(fill.asset, None)
        else:
            self.reduced_entries.pop(fill.asset, None)
            action = self.pending_sales.get(order_id)
            if action is not None and not action["applied"]:
                self._apply_sale_transitions(fill, action["transitions"])
                action["applied"] = True
            self.last_sell_dates[fill.asset] = str(fill.trade_date)
            if fill.position_after <= 1e-9:
                self.positions.pop(fill.asset, None)

        if order_id in self._terminal_orders:
            self._terminal_orders.discard(order_id)
            self.pending_entries.pop(order_id, None)
            self.pending_sales.pop(order_id, None)
            self.pending_readds.pop(order_id, None)

    def _apply_sale_transitions(self, fill: Any, transitions: dict[str, bool]) -> None:
        rules = self.positions.get(fill.asset)
        if rules is not None:
            if transitions.get("shadow_stage_1"):
                rules.shadow_stage = max(rules.shadow_stage, 1)
            if transitions.get("shadow_stage_2"):
                rules.shadow_stage = max(rules.shadow_stage, 2)
            if transitions.get("white_trim"):
                rules.below_white = 0
                rules.rearm = True
        if transitions.get("amv_fast"):
            self.fast_trimmed = True

    def submit_exits(self, ctx, positions, plan, full_exit_timing_for):
        full_exits, partial_sales = plan.full, plan.partial
        full_exit_timing = {}
        full_exit_transitions = {}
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
            timing = full_exit_timing.get(key, full_exit_timing_for(reason))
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

    def has_pending_sale(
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
            for item in self.pending_sales.values()
        )

    def has_pending_sale_reason(self, reason: str) -> bool:
        return any(reason in item["reason"].split("+") for item in self.pending_sales.values())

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
        if self.has_pending_sale(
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
        self.pending_sales[order_id] = {
            "asset": asset,
            "reason": reason,
            "timing": timing,
            "transitions": dict(transitions or {}),
            "applied": False,
        }
        return order_id

    def _cancel_pending_partial_sales(self, ctx: Any, asset: str) -> None:
        partial_reasons = {"amv_fast", "amv_trim", "white_trim", "shadow_bear", "shadow_bull_ma5"}
        for order_id, item in tuple(self.pending_sales.items()):
            if item["asset"] == asset and partial_reasons.intersection(item["reason"].split("+")):
                if not item.get("cancel_requested", False):
                    item["cancel_requested"] = True
                    ctx.cancel_order(order_id)


def _merge_transitions(items: list[dict[str, Any]]) -> dict[str, bool]:
    merged: dict[str, bool] = {}
    for item in items:
        for name, enabled in item["transitions"].items():
            merged[name] = merged.get(name, False) or bool(enabled)
    return merged
