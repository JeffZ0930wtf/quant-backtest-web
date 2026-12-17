"""Read-only point-in-time view and decision commands for strategies."""

from __future__ import annotations

from math import isfinite
from typing import Literal
from typing import Any

import pandas as pd

from app.backtest.account import PositionView
from app.backtest.data import EventTime, normalize_daily_date
from app.universe.timeline import PoolChange, Valuation
from app.backtest.orders import ExecutionTiming, FillView, OrderView, TimeInForce


class StrategyContext:
    """A scoped facade; callers receive views and commands, never the ledger."""

    def __init__(self, engine: Any, trade_date: str, as_of: str | None, phase: str, event_time: EventTime | None = None) -> None:
        self.__engine = engine
        self.trade_date = trade_date
        self.as_of = as_of
        self.phase = phase
        normalized_phase = phase if phase in {"start", "open", "intrabar", "close", "finish"} else "open"
        self.event_time = event_time or EventTime(trade_date, normalized_phase, 0)
        self.params = dict(engine.strategy.params)

    def _reference_day(self, as_of):
        day = self.trade_date if as_of is None else normalize_daily_date(as_of)
        if day > self.trade_date:
            raise ValueError("不能读取未来标的池或估值")
        return day

    def universe(self, name: str, as_of: str | None = None) -> frozenset[str]:
        """Snapshot at the selected simulation session, frozen between refreshes."""
        return self.__engine.universes.members(name, self._reference_day(as_of))

    def universe_change(self, name: str) -> PoolChange | None:
        self.universe(name)
        return self.__engine.universes.changes.get(name)

    def valuation(self, code: str, as_of: str | None = None) -> Valuation | None:
        return self.__engine.data.references.valuation(code, self._reference_day(as_of))

    def history(self, asset: Any, bars: int | None = None, *, after: str | None = None) -> pd.DataFrame:
        return self.__engine._context_history(asset, self.as_of, bars, after=after)

    def histories(self, assets: Any, bars: int | None = None) -> dict[str, pd.DataFrame]:
        """Batch history for declared assets, keyed by canonical asset identity."""
        return self.__engine._context_histories(assets, self.as_of, bars)

    def feature_history(self, name: str, asset: Any) -> pd.DataFrame:
        """Visible daily observations or report versions, oldest first."""
        return self.__engine._context_feature_history(name, asset, self.as_of, self.event_time)

    def cross_section(self, name: str, assets: Any = None) -> pd.DataFrame:
        """Latest visible row per asset, in request order, excluding missing observations."""
        return self.__engine._context_cross_section(name, assets, self.as_of, self.event_time)

    def series(self, name: str, bars: int | None = None) -> pd.Series:
        return self.__engine._context_series(name, self.as_of, bars)

    def feature(self, name: str, asset: Any | None = None) -> dict[str, Any] | None:
        return self.__engine._context_feature(name, asset, self.as_of, self.event_time)

    def selection(self, name: str = "b1", as_of: str | None = None) -> list[dict[str, Any]]:
        cutoff = self.as_of if as_of is None else as_of
        return self.__engine._context_selection(name, cutoff, self.as_of)

    def positions(self, book_id: str | None = None) -> tuple[PositionView, ...]:
        return self.__engine.account.position_views(book_id)

    def position(self, asset: Any, book_id: str = "main") -> PositionView | None:
        key = self.__engine._resolve_asset(asset)
        return self.__engine.account.position(key, book_id)

    def cash(self, book_id: str = "main") -> float:
        return self.__engine.account.cash(book_id)

    def equity(self, book_id: str | None = None) -> float:
        return self.__engine.account.equity(book_id)

    def normalize_quantity(
        self,
        quantity: float,
        *,
        available_quantity: float | None = None,
        below_minimum: Literal["skip", "all"] = "skip",
        allow_full_exit: bool = True,
    ) -> float:
        """Round a decision quantity with this run's lot rules, without submitting it."""
        if isinstance(quantity, bool) or not isinstance(quantity, (int, float)):
            raise ValueError("quantity must be finite nonnegative")
        requested = float(quantity)
        if not isfinite(requested) or requested < 0:
            raise ValueError("quantity must be finite nonnegative")
        if below_minimum != "skip" and below_minimum != "all":
            raise ValueError("below_minimum must be 'skip' or 'all'")
        if below_minimum == "all" and available_quantity is None:
            raise ValueError("available_quantity is required when below_minimum='all'")
        if available_quantity is not None:
            if isinstance(available_quantity, bool) or not isinstance(available_quantity, (int, float)):
                raise ValueError("available_quantity must be finite nonnegative")
            available_quantity = float(available_quantity)
            if not isfinite(available_quantity) or available_quantity < 0:
                raise ValueError("available_quantity must be finite nonnegative")
        if not isinstance(allow_full_exit, bool):
            raise ValueError("allow_full_exit must be a boolean")

        rounded = self.__engine.cost.round_lots(requested)
        if rounded <= 0:
            return available_quantity if below_minimum == "all" else 0.0
        if available_quantity is not None and rounded >= available_quantity:
            return available_quantity if allow_full_exit else 0.0
        return min(rounded, available_quantity) if available_quantity is not None else rounded

    def price(self, asset: Any) -> float | None:
        return self.__engine._context_price(asset)

    def orders(self, *, active_only: bool = True, book_id: str | None = None) -> tuple[OrderView, ...]:
        return self.__engine._context_orders(active_only=active_only, book_id=book_id)

    def target_weights(self, weights: dict[Any, float], *, book_id: str = "main", reason: str = "target", timing: ExecutionTiming = "next_open", tif: TimeInForce = "GTC") -> str:
        return self.__engine._submit_target_weights(self, weights, book_id=book_id, reason=reason, timing=timing, tif=tif)

    def buy(self, asset: Any, *, weight: float | None = None, quantity: float | None = None, book_id: str = "main", reason: str = "signal", timing: ExecutionTiming = "next_open", tif: TimeInForce = "GTC") -> str:
        return self.__engine._submit_order(self, asset=asset, side="buy", weight=weight, quantity=quantity, book_id=book_id, reason=reason, timing=timing, tif=tif)

    def sell(self, asset: Any, *, fraction: float = 1.0, quantity: float | None = None, book_id: str = "main", reason: str = "signal", timing: ExecutionTiming = "next_open", tif: TimeInForce = "GTC") -> str:
        return self.__engine._submit_order(self, asset=asset, side="sell", fraction=fraction, quantity=quantity, book_id=book_id, reason=reason, timing=timing, tif=tif)

    def stop(self, asset: Any, price: float | None, *, book_id: str = "main", quantity: float | None = None, tif: TimeInForce = "GTC") -> str | None:
        return self.__engine._set_stop(self, asset, price, book_id=book_id, quantity=quantity, tif=tif)

    def cancel_order(self, order_id: str) -> None:
        self.__engine._cancel_order(self, order_id)

    def cancel(self, asset: Any, *, book_id: str = "main") -> None:
        self.__engine._cancel(self, asset, book_id=book_id)

    def screen(self, expression: str, *, as_of: str | None = None, universe: Any = None, order_by: str | None = None, limit: int | None = None, params: dict[str, Any] | None = None, **existing_filters: Any) -> list[dict[str, Any]]:
        cutoff = self.as_of if as_of is None else as_of
        return self.__engine._context_screen(expression, cutoff, self.as_of, universe=universe, order_by=order_by, limit=limit, params=params, **existing_filters)

    def log(self, *parts: Any) -> None:
        self.__engine._log(" ".join(str(part) for part in parts))

    def warn(self, message: str) -> None:
        self.__engine._warn(self.trade_date, str(message))


__all__ = ["StrategyContext", "PositionView", "FillView", "OrderView", "EventTime"]
