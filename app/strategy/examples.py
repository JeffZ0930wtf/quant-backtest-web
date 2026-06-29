from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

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


@dataclass(frozen=True)
class Ma5CrossStrategy(BaseStrategy):
    name: str = "ma5-cross"
    ma_window: int = 5

    def run(self, context: StrategyContext) -> StrategyResult:
        asset = context.scope.assets[0]
        data = context.market_data[asset.key].sort_values("trade_date").copy()
        data["ma"] = data["close"].rolling(self.ma_window).mean()

        cash = 1.0
        quantity = 0.0
        trades: list[TradeRecord] = []
        equity_curve: list[EquityPoint] = []

        previous_close: float | None = None
        previous_ma: float | None = None
        for row in data.itertuples(index=False):
            close = float(row.close)
            ma = float(row.ma) if pd.notna(row.ma) else None
            trade_date = str(row.trade_date)

            if previous_close is not None and previous_ma is not None and ma is not None:
                cross_above = previous_close <= previous_ma and close > ma
                cross_below = previous_close >= previous_ma and close < ma
                if quantity == 0 and cash > 0 and cross_above:
                    quantity = cash / close
                    trades.append(
                        TradeRecord(
                            trade_date=trade_date,
                            asset=asset,
                            side="buy",
                            price=close,
                            quantity=quantity,
                            amount=cash,
                        )
                    )
                    cash = 0.0
                elif quantity > 0 and cross_below:
                    amount = quantity * close
                    trades.append(
                        TradeRecord(
                            trade_date=trade_date,
                            asset=asset,
                            side="sell",
                            price=close,
                            quantity=quantity,
                            amount=amount,
                        )
                    )
                    cash = amount
                    quantity = 0.0

            value = cash + (quantity * close)
            equity_curve.append(
                EquityPoint(
                    trade_date=trade_date,
                    value=value,
                    return_rate=value - 1,
                )
            )
            previous_close = close
            previous_ma = ma

        return StrategyResult(
            strategy_name=self.name,
            scope=context.scope,
            payload={
                "asset_count": len(context.scope.assets),
                "ma_window": self.ma_window,
            },
            equity_curve=equity_curve,
            trades=trades,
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
