from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from app.backtest.costs import DEFAULT_COST, TradeCost
from app.backtest.metrics import MetricsInput, compute_metrics, drawdown_series
from app.backtest.models import BacktestContext, BacktestWarning, Signal
from app.backtest.portfolio import Portfolio
from app.market.scope import MarketScope
from app.strategy.base import EquityPoint, PerformanceMetrics, StrategyResult, TradeRecord

DEFAULT_INITIAL_CASH = 1_000_000.0
TRADING_DAYS = 252


class BacktestEngine:
    """Single-asset, bar-by-bar backtester.

    时序契约（不可破坏）：第 t 根 bar 上策略只能看到 ``history = bars[:t]``，
    订单在 **t 日的开盘价** 成交。任何"用当日收盘价决策再按当日成交"的写法都是未来函数。
    """

    def __init__(
        self,
        cost: TradeCost | None = None,
        initial_cash: float = DEFAULT_INITIAL_CASH,
    ) -> None:
        self.cost = cost or DEFAULT_COST
        self.initial_cash = float(initial_cash)

    # ------------------------------------------------------------------ run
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
        dates = data["trade_date"].astype(str).to_numpy()
        opens = data["open"].astype(float).to_numpy()
        closes = data["close"].astype(float).to_numpy()
        highs = data["high"].astype(float).to_numpy() if "high" in data else closes.copy()
        lows = data["low"].astype(float).to_numpy() if "low" in data else closes.copy()
        volumes = data["volume"].astype(float).to_numpy() if "volume" in data else None
        has_hl = "high" in data.columns and "low" in data.columns

        portfolio = Portfolio(initial_cash=self.initial_cash, cost=self.cost)
        trades: list[TradeRecord] = []
        equity_curve: list[EquityPoint] = []
        warnings: list[BacktestWarning] = []
        warning_start: str | None = None
        warning_end: str | None = None
        required_history_bars = getattr(strategy, "required_history_bars", 0)
        held_days = 0

        for i in range(len(dates)):
            trade_date = str(dates[i])
            close_price = float(closes[i])

            if self._is_tradable(i, closes, highs, lows, volumes, has_hl):
                history = data.iloc[:i]  # 视图，不复制；只暴露 t 之前的数据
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
                        execution_price=float(opens[i]),
                        signal=signal,
                    )
                    if trade:
                        trades.append(trade)

            portfolio.mark(float(highs[i]))
            value = portfolio.value(close_price=close_price)
            if portfolio.position_quantity > 0:
                held_days += 1
            equity_curve.append(
                EquityPoint(
                    trade_date=trade_date,
                    value=value,
                    return_rate=value / self.initial_cash - 1.0,
                )
            )

        if warning_start and warning_end:
            warnings.append(_insufficient_history_warning(warning_start, warning_end))

        # 补齐回撤（需要完整曲线）
        dds = drawdown_series([p.value for p in equity_curve])
        equity_curve = [
            EquityPoint(trade_date=p.trade_date, value=p.value, return_rate=p.return_rate, drawdown=dd)
            for p, dd in zip(equity_curve, dds)
        ]

        metrics = self._metrics(equity_curve, portfolio, held_days)
        strategy_payload = strategy.result_payload() if hasattr(strategy, "result_payload") else {}
        payload = {
            "asset_count": len(scope.assets),
            "cost": {
                "commission_bps": self.cost.commission_bps,
                "min_commission": self.cost.min_commission,
                "stamp_duty_bps": self.cost.stamp_duty_bps,
                "slippage_bps": self.cost.slippage_bps,
                "lot_size": self.cost.lot_size,
            },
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
            metrics=metrics,
        )

    # ------------------------------------------------------------- internals
    def _validate_columns(self, data: pd.DataFrame) -> None:
        required_columns = {"trade_date", "open", "close"}
        if not required_columns.issubset(data.columns):
            msg = "BacktestEngine requires open and close columns."
            raise ValueError(msg)

    def _is_tradable(
        self,
        i: int,
        closes: np.ndarray,
        highs: np.ndarray,
        lows: np.ndarray,
        volumes: np.ndarray | None,
        has_hl: bool,
    ) -> bool:
        """停牌（成交量为 0）与一字板（最高=最低且涨跌停）不可成交。"""
        if volumes is not None and np.isfinite(volumes[i]) and volumes[i] <= 0:
            return False
        if has_hl and i > 0 and closes[i - 1] > 0 and highs[i] == lows[i]:
            move = closes[i] / closes[i - 1] - 1.0
            if abs(move) >= 0.095:
                return False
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
        asset: Any,
        trade_date: str,
        execution_price: float,
        signal: Signal,
    ) -> TradeRecord | None:
        if signal == Signal.BUY:
            if portfolio.position_quantity > 0:
                portfolio.ignore(asset, trade_date, Signal.BUY, "already_in_position")
                return None
            return portfolio.buy_all(asset, trade_date=trade_date, execution_price=execution_price)
        if signal == Signal.SELL:
            if portfolio.position_quantity <= 0:
                portfolio.ignore(asset, trade_date, Signal.SELL, "no_position")
                return None
            return portfolio.sell_all(asset, trade_date=trade_date, execution_price=execution_price)
        return None

    def _metrics(
        self,
        equity_curve: list[EquityPoint],
        portfolio: Portfolio,
        held_days: int,
    ) -> PerformanceMetrics:
        values = [p.value for p in equity_curve]
        years = max(len(values) / TRADING_DAYS, 1e-9)
        mean_value = float(np.mean(values)) if values else 0.0
        turnover = (portfolio.gross_turnover / mean_value) if mean_value > 0 else 0.0
        if years >= 0.25 and mean_value > 0:
            turnover /= years
        raw = compute_metrics(
            MetricsInput(
                # 首个交易日收盘前已经建仓，所以权益曲线第一点已含成本；把初始资金补在序列前面，
                # 免得 initial_value 被成本污染、首日收益丢失。
                values=[self.initial_cash, *values],
                round_trip_returns=portfolio.round_trips,
                exposure=(held_days / len(values)) if values else 0.0,
                turnover=turnover,
            )
        )
        return PerformanceMetrics(**raw)


def _insufficient_history_warning(start_date: str, end_date: str) -> BacktestWarning:
    return BacktestWarning(
        code="insufficient_history",
        message="History length is below required_history_bars; signal treated as hold.",
        start_date=start_date,
        end_date=end_date,
    )
