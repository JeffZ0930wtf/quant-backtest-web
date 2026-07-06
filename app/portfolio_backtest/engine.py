from __future__ import annotations

import pandas as pd

from app.assets.normalization import normalize_stock_code
from app.portfolio_backtest.account import PortfolioAccount
from app.portfolio_backtest.models import (
    DailySelection,
    PortfolioBacktestRequest,
    PortfolioBacktestResult,
    PositionLimit,
)
from app.screener.engine import ScreenerEngine
from app.screener.models import ScreenerRequest
from app.strategy.base import EquityPoint, PerformanceMetrics


class PortfolioBacktestEngine:
    def run(
        self,
        request: PortfolioBacktestRequest,
        market_data: dict[str, pd.DataFrame],
    ) -> PortfolioBacktestResult:
        if request.universe.type != "manual":
            msg = "Universe type all_a is not supported in phase D"
            raise ValueError(msg)

        assets = {normalize_stock_code(code).key: normalize_stock_code(code) for code in request.universe.codes}
        account = PortfolioAccount(initial_cash=1.0)
        equity_curve: list[EquityPoint] = []
        trades = []
        snapshots = []
        daily_selections: list[DailySelection] = []
        warnings: list[str] = []

        for execution_date in self._trading_dates(request, market_data):
            previous_date = self._previous_date(execution_date, market_data)
            if previous_date is None:
                continue

            screener_result = ScreenerEngine().run(
                ScreenerRequest(
                    trade_date=previous_date,
                    universe=request.universe,
                    factors=request.factor_requests,
                    indicators=request.indicators,
                    filters=request.screening_rules,
                    sort=request.ranking_rules,
                    limit=request.position_limits.max_positions,
                ),
                self._history_before(execution_date, market_data),
            )
            warnings.extend(_dedupe_new(warnings, screener_result.warnings))
            candidates = screener_result.results[: request.position_limits.max_positions]
            daily_selections.append(
                DailySelection(
                    trade_date=execution_date,
                    selection_date=previous_date,
                    execution_date=execution_date,
                    candidates=[
                        {
                            "asset": item.asset.model_dump(mode="json"),
                            "rank": item.rank,
                            "fields": item.fields,
                        }
                        for item in candidates
                    ],
                )
            )

            execution_prices = self._prices_on(execution_date, market_data, "open")
            close_prices = self._prices_on(execution_date, market_data, "close")
            target_weights = self._target_weights(candidates, request.position_limits)
            trades.extend(account.rebalance(target_weights, execution_prices, assets, execution_date))
            snapshot = account.snapshot(close_prices, assets, execution_date)
            snapshots.append(snapshot)
            start_value = equity_curve[0].value if equity_curve else 1.0
            equity_curve.append(
                EquityPoint(
                    trade_date=execution_date,
                    value=snapshot.total_value,
                    return_rate=round(snapshot.total_value / start_value - 1, 10),
                )
            )

        metrics = _metrics(equity_curve)
        return PortfolioBacktestResult(
            strategy_name=request.strategy_name,
            scope=request.scope,
            equity_curve=equity_curve,
            trades=trades,
            positions=snapshots,
            daily_selections=daily_selections,
            metrics=metrics,
            payload={"position_limits": request.position_limits.model_dump(mode="json")},
            warnings=warnings,
        )

    @staticmethod
    def _trading_dates(
        request: PortfolioBacktestRequest,
        market_data: dict[str, pd.DataFrame],
    ) -> list[str]:
        dates = sorted(
            {
                str(row.trade_date)
                for data in market_data.values()
                if data is not None and not data.empty
                for row in data.itertuples()
                if request.scope.start_date <= str(row.trade_date) <= request.scope.end_date
            }
        )
        return dates

    @staticmethod
    def _previous_date(execution_date: str, market_data: dict[str, pd.DataFrame]) -> str | None:
        previous_dates = sorted(
            {
                str(row.trade_date)
                for data in market_data.values()
                if data is not None and not data.empty
                for row in data.itertuples()
                if str(row.trade_date) < execution_date
            }
        )
        return previous_dates[-1] if previous_dates else None

    @staticmethod
    def _history_before(
        execution_date: str,
        market_data: dict[str, pd.DataFrame],
    ) -> dict[str, pd.DataFrame]:
        result: dict[str, pd.DataFrame] = {}
        for asset_key, data in market_data.items():
            if data is None or data.empty:
                continue
            frame = data.copy()
            frame["trade_date"] = frame["trade_date"].astype(str)
            result[asset_key] = frame[frame["trade_date"] < execution_date].sort_values("trade_date")
        return result

    @staticmethod
    def _prices_on(
        trade_date: str,
        market_data: dict[str, pd.DataFrame],
        field: str,
    ) -> dict[str, float]:
        prices: dict[str, float] = {}
        for asset_key, data in market_data.items():
            if data is None or data.empty:
                continue
            frame = data.copy()
            frame["trade_date"] = frame["trade_date"].astype(str)
            rows = frame[frame["trade_date"] == trade_date]
            if not rows.empty and field in rows.columns:
                prices[asset_key] = float(rows.iloc[-1][field])
        return prices

    @staticmethod
    def _target_weights(candidates: list, limits: PositionLimit) -> dict[str, float]:
        if not candidates:
            return {}
        raw_weight = (1.0 - limits.cash_reserve) / len(candidates)
        weight = min(raw_weight, limits.max_weight_per_asset)
        return {item.asset.key: round(weight, 10) for item in candidates}


def _metrics(equity_curve: list[EquityPoint]) -> PerformanceMetrics:
    if not equity_curve:
        return PerformanceMetrics(start_value=0.0, end_value=0.0, total_return=0.0, max_drawdown=0.0)
    values = [item.value for item in equity_curve]
    start_value = values[0]
    end_value = values[-1]
    peak = values[0]
    max_drawdown = 0.0
    for value in values:
        peak = max(peak, value)
        drawdown = value / peak - 1 if peak else 0.0
        max_drawdown = min(max_drawdown, drawdown)
    return PerformanceMetrics(
        start_value=start_value,
        end_value=end_value,
        total_return=round(end_value / start_value - 1, 10) if start_value else 0.0,
        max_drawdown=round(max_drawdown, 10),
    )


def _dedupe_new(existing: list[str], incoming: list[str]) -> list[str]:
    return [item for item in incoming if item not in existing]
