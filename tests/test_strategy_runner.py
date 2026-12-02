from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
import pytest

from app.backtest.models import BacktestContext, Signal
from app.backtest.costs import DEFAULT_COST
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.market.history import MarketHistoryService
from app.market.scope import AssetRef, MarketScope
from app.strategy.base import (
    BaseStrategy,
    StrategyContext,
    StrategyResult,
    StrategySpec,
    StrategyType,
)
from app.strategy.registry import get_strategy
from app.strategy.runner import run_strategy
from tests.test_market_scope import _bars


@dataclass(frozen=True)
class BuyAndHoldStrategy(BaseStrategy):
    name: str = "buy_and_hold"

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


@dataclass(frozen=True)
class AlwaysBuySignalStrategy:
    name: str = "always_buy"
    required_history_bars: int = 1

    def generate_signal(self, context: BacktestContext) -> Signal:
        return Signal.BUY


def test_run_strategy_passes_scope_and_market_data_to_strategy(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(_bars("000001.SZ"), asset_type="stock", code="000001.SZ")
    store.write_daily_bars(_bars("000001.SH"), asset_type="index", code="000001.SH")
    scope = MarketScope(
        assets=[AssetRef.parse("stock:000001.SZ"), AssetRef.parse("index:000001.SH")],
        start_date="20260101",
        end_date="20260131",
    )
    history_service = MarketHistoryService(DuckDBMarketData(store))

    result = run_strategy(
        StrategySpec(
            name="buy_and_hold",
            strategy=BuyAndHoldStrategy(),
            strategy_type=StrategyType.CUSTOM,
        ),
        scope,
        history_service,
    )

    assert result.strategy_name == "buy_and_hold"
    assert result.scope == scope
    assert result.payload == {
        "asset_count": 2,
        "first_close": 10.5,
        "last_close": 10.2,
    }


def test_run_strategy_requires_explicit_time_range(tmp_path) -> None:
    scope = MarketScope(assets=[AssetRef.parse("stock:000001.SZ")])
    history_service = MarketHistoryService(DuckDBMarketData(MarketDataStore(tmp_path)))

    try:
        run_strategy(
            StrategySpec(
                name="buy_and_hold",
                strategy=BuyAndHoldStrategy(),
                strategy_type=StrategyType.CUSTOM,
            ),
            scope,
            history_service,
        )
    except ValueError as exc:
        assert "requires start_date and end_date" in str(exc)
    else:
        raise AssertionError("run_strategy should require explicit start_date and end_date")


def test_run_strategy_dispatches_signal_strategy_to_backtest_engine(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(
        pd.DataFrame(
            [
                {"ts_code": "000001.SZ", "trade_date": "20260101", "open": 10.0, "close": 10.0},
                {"ts_code": "000001.SZ", "trade_date": "20260102", "open": 10.0, "close": 12.0},
            ]
        ),
        asset_type="stock",
        code="000001.SZ",
    )
    scope = MarketScope(
        assets=[AssetRef.parse("stock:000001.SZ")],
        start_date="20260101",
        end_date="20260131",
    )
    history_service = MarketHistoryService(DuckDBMarketData(store))

    result = run_strategy(
        StrategySpec(
            name="always_buy",
            strategy=AlwaysBuySignalStrategy(),
            strategy_type=StrategyType.SIGNAL,
        ),
        scope,
        history_service,
    )

    assert result.strategy_name == "always_buy"
    assert len(result.trades) == 1
    assert result.trades[0].trade_date == "20260102"
    # 次日开盘成交：t 日信号、t+1 开盘价 10.0 买入（含 2bp 滑点），整手 100 股
    fill = DEFAULT_COST.buy_fill_price(10.0)
    quantity = DEFAULT_COST.affordable_quantity(1_000_000.0, fill)
    cash = 1_000_000.0 - quantity * fill - DEFAULT_COST.buy_fee(quantity * fill)
    assert result.trades[0].price == pytest.approx(fill)
    assert result.trades[0].quantity == pytest.approx(quantity)
    assert result.equity_curve[-1].value == pytest.approx(cash + quantity * 12.0)


def test_get_strategy_returns_strategy_metadata() -> None:
    strategy = get_strategy("ma5-cross")

    assert strategy.name == "ma5-cross"
    assert strategy.strategy_type == StrategyType.SIGNAL
