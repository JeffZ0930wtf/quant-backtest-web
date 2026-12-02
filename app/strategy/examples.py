from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from app.backtest.costs import DEFAULT_COST
from app.backtest.metrics import MetricsInput, compute_metrics, drawdown_series
from app.backtest.models import BacktestContext, Signal
from app.strategy.base import (
    BaseStrategy,
    EquityPoint,
    PerformanceMetrics,
    SignalStrategy,
    StrategyContext,
    StrategyResult,
    TradeRecord,
)

DEFAULT_INITIAL_CASH = 1_000_000.0


@dataclass(frozen=True)
class BuyAndHoldStrategy(BaseStrategy):
    """买入并持有：第一天开盘满仓买入（含成本与整手），一直持有到期末。"""

    name: str = "buy-and-hold"
    initial_cash: float = DEFAULT_INITIAL_CASH

    def run(self, context: StrategyContext) -> StrategyResult:
        asset = context.scope.assets[0]
        data = context.market_data[asset.key].sort_values("trade_date").reset_index(drop=True)
        cost = DEFAULT_COST

        first_open = float(data.iloc[0]["open"]) if "open" in data.columns else float(data.iloc[0]["close"])
        fill = cost.buy_fill_price(first_open)
        quantity = cost.affordable_quantity(self.initial_cash, fill)
        amount = quantity * fill
        fee = cost.buy_fee(amount)
        cash = self.initial_cash - amount - fee

        values: list[float] = []
        for row in data.itertuples(index=False):
            values.append(cash + quantity * float(row.close))
        dds = drawdown_series(values)
        equity_curve = [
            EquityPoint(
                trade_date=str(row.trade_date),
                value=value,
                return_rate=value / self.initial_cash - 1.0,
                drawdown=dd,
            )
            for row, value, dd in zip(data.itertuples(index=False), values, dds)
        ]

        last = float(data.iloc[-1]["close"])
        pnl = (quantity * last * (1 - cost.slippage_bps / 10_000.0)) - (amount + fee)
        raw = compute_metrics(
            MetricsInput(
                # 首日开盘就买入，权益曲线第一点已含成本，补上初始资金作为基准
                values=[self.initial_cash, *values],
                round_trip_returns=[pnl / (amount + fee)] if quantity > 0 else [],
                exposure=1.0 if quantity > 0 else 0.0,
                turnover=(amount / float(np.mean(values)) * 252 / max(len(values), 1)) if values else 0.0,
            )
        )
        return StrategyResult(
            strategy_name=self.name,
            scope=context.scope,
            payload={"asset_count": len(context.scope.assets), "note": "buy on first open, hold to end"},
            equity_curve=equity_curve,
            trades=[
                TradeRecord(
                    trade_date=str(data.iloc[0]["trade_date"]),
                    asset=asset,
                    side="buy",
                    price=fill,
                    quantity=quantity,
                    amount=amount,
                    fee=fee,
                    reason="signal",
                    cash_after=cash,
                    position_after=quantity,
                )
            ],
            metrics=PerformanceMetrics(**raw),
        )


@dataclass(frozen=True)
class Ma5CrossStrategy(SignalStrategy):
    name: str = "ma5-cross"
    ma_window: int = 5

    @property
    def required_history_bars(self) -> int:
        return self.ma_window + 1

    def generate_signal(self, context: BacktestContext) -> Signal:
        data = context.history.sort_values("trade_date")
        closes = data["close"].to_numpy(dtype=float)
        if len(closes) < self.ma_window + 1:
            return Signal.HOLD
        ma = float(np.mean(closes[-self.ma_window :]))
        prev_ma = float(np.mean(closes[-self.ma_window - 1 : -1]))
        prev_close = float(closes[-2])
        current_close = float(closes[-1])

        if prev_close <= prev_ma and current_close > ma:
            return Signal.BUY
        if prev_close >= prev_ma and current_close < ma:
            return Signal.SELL
        return Signal.HOLD

    def result_payload(self) -> dict[str, int]:
        return {"ma_window": self.ma_window}
