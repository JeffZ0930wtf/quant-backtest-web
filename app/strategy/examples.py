from __future__ import annotations

from dataclasses import dataclass

from app.strategy.base import BaseStrategy, StrategyContext, StrategyResult


@dataclass(frozen=True)
class BuyAndHoldStrategy(BaseStrategy):
    name: str = "buy-and-hold"

    def run(self, context: StrategyContext) -> StrategyResult:
        first_asset = context.scope.assets[0].key
        data = context.market_data[first_asset]
        return StrategyResult(
            strategy_name=self.name,
            scope=context.scope,
            payload={
                "asset_count": len(context.scope.assets),
                "first_close": data.iloc[0]["close"],
                "last_close": data.iloc[-1]["close"],
            },
        )
