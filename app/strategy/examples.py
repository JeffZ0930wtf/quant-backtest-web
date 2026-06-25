from __future__ import annotations

from dataclasses import dataclass

from app.strategy.base import (
    BaseStrategy,
    EquityPoint,
    PerformanceMetrics,
    StrategyContext,
    StrategyResult,
    TradeRecord,
)


@dataclass(frozen=True)
class BuyAndHoldStrategy(BaseStrategy):
    name: str = "buy-and-hold"

    def run(self, context: StrategyContext) -> StrategyResult:
        asset = context.scope.assets[0]
        data = context.market_data[asset.key]
        first_close = float(data.iloc[0]["close"])
        quantity = 1 / first_close
        equity_curve = [
            EquityPoint(
                trade_date=str(row.trade_date),
                value=float(row.close) * quantity,
                return_rate=(float(row.close) * quantity) - 1,
            )
            for row in data.itertuples(index=False)
        ]
        return StrategyResult(
            strategy_name=self.name,
            scope=context.scope,
            payload={
                "asset_count": len(context.scope.assets),
            },
            equity_curve=equity_curve,
            trades=[
                TradeRecord(
                    trade_date=str(data.iloc[0]["trade_date"]),
                    asset=asset,
                    side="buy",
                    price=first_close,
                    quantity=quantity,
                    amount=1.0,
                )
            ],
            metrics=_metrics(equity_curve),
        )


def _metrics(equity_curve: list[EquityPoint]) -> PerformanceMetrics:
    if not equity_curve:
        return PerformanceMetrics()

    peak = equity_curve[0].value
    max_drawdown = 0.0
    for item in equity_curve:
        peak = max(peak, item.value)
        if peak:
            max_drawdown = max(max_drawdown, 1 - (item.value / peak))

    return PerformanceMetrics(
        start_value=equity_curve[0].value,
        end_value=equity_curve[-1].value,
        total_return=(equity_curve[-1].value / equity_curve[0].value) - 1,
        max_drawdown=max_drawdown,
    )
