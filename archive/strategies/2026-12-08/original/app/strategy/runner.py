from __future__ import annotations

from app.backtest.engine import BacktestEngine
from app.market.history import MarketHistoryService
from app.market.scope import MarketScope
from app.strategy.base import (
    BaseStrategy,
    StrategyContext,
    StrategyResult,
    StrategySpec,
    StrategyType,
)


def run_strategy(
    strategy: BaseStrategy | StrategySpec,
    scope: MarketScope,
    history_service: MarketHistoryService,
) -> StrategyResult:
    if not scope.start_date or not scope.end_date:
        msg = "Strategy execution requires start_date and end_date."
        raise ValueError(msg)

    market_data = history_service.query(scope)
    strategy_spec = _normalize_strategy(strategy)
    if strategy_spec.strategy_type == StrategyType.SIGNAL:
        return BacktestEngine().run(strategy_spec.strategy, scope, market_data)

    context = StrategyContext(scope=scope, market_data=market_data)
    return strategy_spec.strategy.run(context)


def _normalize_strategy(strategy: BaseStrategy | StrategySpec) -> StrategySpec:
    if isinstance(strategy, StrategySpec):
        return strategy
    return StrategySpec(
        name=strategy.name,
        strategy=strategy,
        strategy_type=StrategyType.CUSTOM,
    )
