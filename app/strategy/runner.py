from __future__ import annotations

from app.market.history import MarketHistoryService
from app.market.scope import MarketScope
from app.strategy.base import BaseStrategy, StrategyContext, StrategyResult


def run_strategy(
    strategy: BaseStrategy,
    scope: MarketScope,
    history_service: MarketHistoryService,
) -> StrategyResult:
    if not scope.start_date or not scope.end_date:
        msg = "Strategy execution requires start_date and end_date."
        raise ValueError(msg)

    market_data = history_service.query(scope)
    context = StrategyContext(scope=scope, market_data=market_data)
    return strategy.run(context)
