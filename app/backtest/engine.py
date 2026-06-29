from __future__ import annotations

from typing import Any

import pandas as pd

from app.backtest.models import BacktestContext, BacktestWarning, Signal
from app.backtest.portfolio import Portfolio
from app.market.scope import MarketScope
from app.strategy.base import EquityPoint, PerformanceMetrics, StrategyResult, TradeRecord


class BacktestEngine:
    def run(
        self,
        strategy: Any,
        scope: MarketScope,
        market_data: dict[str, pd.DataFrame],
    ) -> StrategyResult:
        if len(scope.assets) != 1:
            msg = "BacktestEngine first phase supports exactly one asset."
            raise ValueError(msg)

        asset = scope.assets[0]
        data = market_data.get(asset.key)
        if data is None or data.empty:
            msg = f"No market data for asset: {asset.key}"
            raise ValueError(msg)
        self._validate_columns(data)

        data = data.sort_values("trade_date").reset_index(drop=True)
        portfolio = Portfolio()
        trades: list[TradeRecord] = []
        equity_curve: list[EquityPoint] = []
        warnings: list[BacktestWarning] = []
        warning_start: str | None = None
        warning_end: str | None = None
        required_history_bars = getattr(strategy, "required_history_bars", 0)

        for index, row in data.iterrows():
            trade_date = str(row["trade_date"])
            close_price = float(row["close"])

            if self._is_tradable(row):
                history = data.iloc[:index].copy()
                if len(history) < required_history_bars:
                    warning_start = warning_start or trade_date
                    warning_end = trade_date
                else:
                    if warning_start and warning_end:
                        warnings.append(_insufficient_history_warning(warning_start, warning_end))
                        warning_start = None
                        warning_end = None

                    context = BacktestContext(
                        scope=scope,
                        asset=asset,
                        history=history,
                        execution_date=trade_date,
                        position_quantity=portfolio.position_quantity,
                    )
                    signal = self._normalize_signal(strategy.generate_signal(context))
                    trade = self._execute_signal(
                        portfolio=portfolio,
                        asset=asset,
                        trade_date=trade_date,
                        execution_price=float(row["open"]),
                        signal=signal,
                    )
                    if trade:
                        trades.append(trade)

            value = portfolio.value(close_price=close_price)
            equity_curve.append(
                EquityPoint(
                    trade_date=trade_date,
                    value=value,
                    return_rate=value - 1,
                )
            )

        if warning_start and warning_end:
            warnings.append(_insufficient_history_warning(warning_start, warning_end))

        strategy_payload = strategy.result_payload() if hasattr(strategy, "result_payload") else {}
        payload = {
            "asset_count": len(scope.assets),
            **strategy_payload,
            "ignored_signals": portfolio.ignored_signals,
            "warnings": [item.to_dict() for item in warnings],
        }

        return StrategyResult(
            strategy_name=strategy.name,
            scope=scope,
            payload=payload,
            equity_curve=equity_curve,
            trades=trades,
            metrics=_metrics(equity_curve),
        )

    def _validate_columns(self, data: pd.DataFrame) -> None:
        required_columns = {"trade_date", "open", "close"}
        if not required_columns.issubset(data.columns):
            msg = "BacktestEngine requires open and close columns."
            raise ValueError(msg)

    def _is_tradable(self, row: pd.Series) -> bool:
        return True

    def _normalize_signal(self, value: Any) -> Signal:
        if value is None:
            return Signal.HOLD
        try:
            return value if isinstance(value, Signal) else Signal(value)
        except ValueError as exc:
            msg = f"Invalid signal: {value}"
            raise ValueError(msg) from exc

    def _execute_signal(
        self,
        *,
        portfolio: Portfolio,
        asset,
        trade_date: str,
        execution_price: float,
        signal: Signal,
    ) -> TradeRecord | None:
        if signal == Signal.BUY:
            return portfolio.buy_all(asset, trade_date=trade_date, execution_price=execution_price)
        if signal == Signal.SELL:
            return portfolio.sell_all(asset, trade_date=trade_date, execution_price=execution_price)
        return None


def _insufficient_history_warning(start_date: str, end_date: str) -> BacktestWarning:
    return BacktestWarning(
        code="insufficient_history",
        message="History length is below required_history_bars; signal treated as hold.",
        start_date=start_date,
        end_date=end_date,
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
