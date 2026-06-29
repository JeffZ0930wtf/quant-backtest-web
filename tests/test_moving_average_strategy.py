from __future__ import annotations

import pandas as pd
import pytest

from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.market.history import MarketHistoryService
from app.market.scope import AssetRef, MarketScope
from app.strategy.registry import get_strategy
from app.strategy.runner import run_strategy


def test_ma5_cross_strategy_buys_on_cross_above_and_sells_on_cross_below(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(
        pd.DataFrame(
            [
                {"ts_code": "000001.SZ", "trade_date": "20260101", "open": 10.0, "close": 10.0},
                {"ts_code": "000001.SZ", "trade_date": "20260102", "open": 10.0, "close": 10.0},
                {"ts_code": "000001.SZ", "trade_date": "20260105", "open": 10.0, "close": 10.0},
                {"ts_code": "000001.SZ", "trade_date": "20260106", "open": 10.0, "close": 10.0},
                {"ts_code": "000001.SZ", "trade_date": "20260107", "open": 9.0, "close": 9.0},
                {"ts_code": "000001.SZ", "trade_date": "20260108", "open": 11.0, "close": 11.0},
                {"ts_code": "000001.SZ", "trade_date": "20260109", "open": 11.0, "close": 8.0},
                {"ts_code": "000001.SZ", "trade_date": "20260112", "open": 8.0, "close": 8.0},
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

    result = run_strategy(
        get_strategy("ma5-cross"),
        scope,
        MarketHistoryService(DuckDBMarketData(store)),
    )

    assert result.strategy_name == "ma5-cross"
    assert result.payload == {
        "asset_count": 1,
        "ma_window": 5,
        "ignored_signals": [],
        "warnings": [
            {
                "code": "insufficient_history",
                "message": "History length is below required_history_bars; signal treated as hold.",
                "start_date": "20260101",
                "end_date": "20260108",
            }
        ],
    }
    assert [trade.side for trade in result.trades] == ["buy", "sell"]
    assert result.trades[0].trade_date == "20260109"
    assert result.trades[0].price == 11.0
    assert result.trades[0].quantity == pytest.approx(1 / 11)
    assert result.trades[1].trade_date == "20260112"
    assert result.trades[1].price == 8.0
    assert result.trades[1].quantity == pytest.approx(1 / 11)
    assert [point.trade_date for point in result.equity_curve] == [
        "20260101",
        "20260102",
        "20260105",
        "20260106",
        "20260107",
        "20260108",
        "20260109",
        "20260112",
    ]
    assert result.equity_curve[-1].value == pytest.approx(8 / 11)
    assert result.equity_curve[-1].return_rate == pytest.approx((8 / 11) - 1)
    assert result.metrics.start_value == 1.0
    assert result.metrics.end_value == pytest.approx(8 / 11)
    assert result.metrics.total_return == pytest.approx((8 / 11) - 1)
    assert result.metrics.max_drawdown == pytest.approx(1 - (8 / 11))
