"""固定权重分账或每日调仓。只接收主策略已确认的准入、离场和目标规模。"""

from __future__ import annotations

from typing import Any

from app.backtest.orders import BookSpec
from strategies.blocks.universe.fixed_indices import INDEX_ASSETS, sleeve_code
from strategies.blocks._settings import Controls


INDEX_WEIGHTS = Controls(
    defaults={
        "rebalance": "none",
    },
    fields={
        "rebalance": {"label": "组合调仓方式", "group": "组合配置", "type": "select", "options": [{"value": "none", "label": "持有期间不再调仓"}, {"value": "daily", "label": "每日调整到目标权重"}], "description": "每日调仓模式将指数权重合并管理。"},
    },
)


class IndexWeights:
    def __init__(self, sleeves, rebalance):
        if rebalance not in {"none", "daily"}:
            raise ValueError("rebalance must be 'none' or 'daily'")
        self.daily = rebalance == "daily"
        self._sleeves = sleeves
        self._last_exit_date: dict[tuple[str, str], str] = {}
        self._inactive_sleeves: set[str] = set()
        self._pending_entries: dict[str, tuple[str, str]] = {}
        self._pending_exits: dict[str, tuple[str, str]] = {}
        self._pending_targets: set[str] = set()

    def books(self) -> tuple[BookSpec, ...]:
        if self.daily:
            return (BookSpec(book_id="main", weight=1.0),)
        return tuple(BookSpec(book_id=code, weight=weight) for code, weight in self._sleeves)

    def on_order(self, ctx: Any, order: Any) -> None:
        if order.status in {"filled", "canceled", "rejected", "expired"}:
            self._pending_entries.pop(order.order_id, None)
            self._pending_exits.pop(order.order_id, None)
            self._pending_targets.discard(order.order_id)

    def on_fill(self, fill):
        key = (fill.book_id, fill.asset)
        if fill.side == "buy":
            self._last_exit_date.pop(key, None)
            code = sleeve_code(fill.asset)
            if code is not None:
                self._inactive_sleeves.discard(code)
        elif fill.position_after <= 1e-9:
            self._last_exit_date[key] = str(fill.trade_date)
            if fill.reason == "peak_stop":
                code = sleeve_code(fill.asset)
                if code is not None:
                    self._inactive_sleeves.add(code)

    def exit_market(self, ctx, positions, exit_reason, resolve_exit):
        self._cancel_pending_entries(ctx)
        if self.daily and exit_reason != "ma_break":
            if not self._pending_targets:
                order_id = ctx.target_weights({}, book_id="main", reason=exit_reason, timing="same_close", tif="DAY")
                self._pending_targets.add(order_id)
            return
        for position in positions:
            reason, timing = resolve_exit(position)
            self._submit_exit(ctx, position.asset, position.book_id, reason, timing)

    def rebalance(self, ctx, positions, market, candidates, peak_stops, hold_exits, *, listed=None):
        entry_signal = market.entry
        if entry_signal:
            self._inactive_sleeves.difference_update(sleeve_code(asset) for asset in candidates)
        if self.daily:
            if self._pending_exits or self._pending_targets:
                return
            active_codes = {sleeve_code(position.asset) for position in positions}
            active_codes.discard(None)
            if entry_signal:
                active_codes.update(sleeve_code(asset) for asset in candidates)
            active = bool(active_codes)
            if active:
                weights: dict[str, float] = {}
                reason = "amv_entry" if entry_signal else "daily_rebalance"
                if peak_stops or hold_exits:
                    reason = "peak_stop" if peak_stops else "hold_end"
                for code, weight in self._sleeves:
                    asset = INDEX_ASSETS[code]
                    if listed is not None and asset not in listed and code not in active_codes:
                        continue
                    weights[asset] = (
                        0.0
                        if asset in peak_stops or asset in hold_exits or code in self._inactive_sleeves or code not in active_codes
                        else market.size * weight
                    )
                exited_today = any(
                    self._last_exit_date.get(("main", asset)) == ctx.trade_date
                    for asset in INDEX_ASSETS.values()
                )
                order_id = ctx.target_weights(
                    weights,
                    book_id="main",
                    reason=reason,
                    timing="next_open" if exited_today else "same_close",
                    tif="DAY",
                )
                self._pending_targets.add(order_id)
        else:
            by_asset = {(position.book_id, position.asset): position for position in positions}
            for code, _weight in self._sleeves:
                asset = INDEX_ASSETS[code]
                position = by_asset.get((code, asset))
                if position is not None:
                    if asset in peak_stops:
                        self._submit_exit(ctx, asset, code, "peak_stop", "same_close")
                    elif asset in hold_exits:
                        self._submit_exit(ctx, asset, code, "hold_end", "same_close")
                    elif market.restored and asset in candidates and not self._entry_pending(asset, code):
                        oid = ctx.target_weights({asset: 1.0}, book_id=code, reason="amv_restore",
                                                 timing="same_close", tif="DAY")
                        self._pending_entries[oid] = (code, asset)
                    continue
                if asset in candidates and code not in self._inactive_sleeves and not self._entry_pending(asset, code):
                    timing = (
                        "next_open"
                        if self._last_exit_date.get((code, asset)) == ctx.trade_date
                        else "same_close"
                    )
                    order_id = ctx.buy(
                        asset,
                        weight=market.size,
                        book_id=code,
                        reason="amv_entry",
                        timing=timing,
                        tif="DAY",
                    )
                    self._pending_entries[order_id] = (code, asset)

    def _entry_pending(self, asset: str, book_id: str) -> bool:
        return any(value == (book_id, asset) for value in self._pending_entries.values())

    def _cancel_pending_entries(self, ctx: Any) -> None:
        for order_id in tuple(self._pending_entries):
            ctx.cancel_order(order_id)

    def _submit_exit(self, ctx: Any, asset: str, book_id: str, reason: str, timing: str) -> None:
        if any(value == (book_id, asset) for value in self._pending_exits.values()):
            return
        order_id = ctx.sell(
            asset,
            book_id=book_id,
            reason=reason,
            timing=timing,
            tif="DAY",
        )
        self._pending_exits[order_id] = (book_id, asset)
