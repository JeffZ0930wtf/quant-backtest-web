"""Decision-only strategy SDK used by the single backtest engine."""

from __future__ import annotations

from typing import Any

from app.backtest.account import PositionView
from app.backtest.context import StrategyContext
from app.backtest.data import DataRequirements, EventTime
from app.backtest.orders import (
    BookSpec, ExecutionPolicy, ExecutionTiming, FillView, MarketPhase, Order, OrderStatus,
    OrderView, TimeInForce, deserialize_execution_policy, serialize_execution_policy,
)


class DecisionStrategy:
    """A source-level strategy that declares inputs and submits decisions only."""

    key: str = ""
    label: str = ""
    default_params: dict[str, Any] = {}

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.params = dict(self.default_params)
        if params:
            self.params.update({key: value for key, value in params.items() if value is not None})

    def requirements(self) -> DataRequirements:
        return DataRequirements()

    def books(self) -> tuple[BookSpec, ...]:
        """Declare the strategy's logical books independently of execution settings."""
        return (BookSpec("main", 1.0),)

    def select_candidates(self, ctx: StrategyContext) -> list[dict[str, Any]] | None:
        """Optionally expose a decision candidate set; the engine never calls it automatically."""
        return None

    def on_start(self, ctx: Any) -> None:
        pass

    def on_universe_changed(self, ctx: StrategyContext, change: Any) -> None:
        """Before the opening match. The strategy chooses whether to react."""

    def on_open(self, ctx: StrategyContext) -> None:
        pass

    def on_close(self, ctx: StrategyContext) -> None:
        self.on_bar(ctx)

    def on_bar(self, ctx: Any) -> None:
        """Legacy close callback. New strategies may implement on_open/on_close."""
        pass

    def on_order(self, ctx: StrategyContext, order: OrderView) -> None:
        pass

    def on_fill(self, ctx: Any, fill: FillView) -> None:
        pass

    def on_finish(self, ctx: Any) -> None:
        pass

    def param(self, name: str, default: Any = None) -> Any:
        value = self.params.get(name, default)
        return default if value is None else value

    def param_float(self, name: str, default: float) -> float:
        try:
            return float(self.param(name, default))
        except (TypeError, ValueError):
            return default

    def param_int(self, name: str, default: int) -> int:
        try:
            return int(float(self.param(name, default)))
        except (TypeError, ValueError):
            return default


__all__ = [
    "DecisionStrategy", "DataRequirements", "EventTime", "ExecutionTiming",
    "TimeInForce", "OrderStatus", "MarketPhase", "Order", "OrderView", "FillView",
    "PositionView", "StrategyContext", "BookSpec",
]
