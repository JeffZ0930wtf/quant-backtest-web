from __future__ import annotations

from dataclasses import dataclass

from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.market.history import MarketHistoryService
from app.market.scope import AssetRef, MarketScope
from app.strategy.base import BaseStrategy, StrategyContext, StrategyResult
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

    result = run_strategy(BuyAndHoldStrategy(), scope, history_service)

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
        run_strategy(BuyAndHoldStrategy(), scope, history_service)
    except ValueError as exc:
        assert "requires start_date and end_date" in str(exc)
    else:
        raise AssertionError("run_strategy should require explicit start_date and end_date")
