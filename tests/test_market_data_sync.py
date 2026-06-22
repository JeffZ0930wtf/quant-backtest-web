from __future__ import annotations

import pandas as pd
import pytest

from app.data.providers.tushare_provider import TushareProvider
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.data.sync.market_data import sync_stock_basic, sync_trade_calendar


class FakeProvider:
    def fetch_trade_calendar(
        self,
        *,
        exchange: str = "SSE",
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "exchange": exchange,
                    "cal_date": "20260102",
                    "is_open": 1,
                    "pretrade_date": "20251231",
                },
                {
                    "exchange": exchange,
                    "cal_date": "20260103",
                    "is_open": 0,
                    "pretrade_date": "20260102",
                },
            ]
        )

    def fetch_stock_basic(
        self,
        *,
        exchange: str = "",
        list_status: str = "L",
        fields: str = "",
    ) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "ts_code": "000001.SZ",
                    "symbol": "000001",
                    "name": "平安银行",
                    "area": "深圳",
                    "industry": "银行",
                    "market": "主板",
                    "list_date": "19910403",
                },
                {
                    "ts_code": "600000.SH",
                    "symbol": "600000",
                    "name": "浦发银行",
                    "area": "上海",
                    "industry": "银行",
                    "market": "主板",
                    "list_date": "19991110",
                },
            ]
        )


def test_sync_stock_basic_writes_parquet_and_queries_with_duckdb(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    result = sync_stock_basic(FakeProvider(), store)

    assert result.dataset == "stock.basic"
    assert result.rows == 2
    assert store.has_stock_basic()

    data = DuckDBMarketData(store).stock_basic(fields=["ts_code", "name"])

    assert data.to_dict("records") == [
        {"ts_code": "000001.SZ", "name": "平安银行"},
        {"ts_code": "600000.SH", "name": "浦发银行"},
    ]


def test_sync_trade_calendar_writes_partitioned_exchange_data(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    result = sync_trade_calendar(
        FakeProvider(),
        store,
        exchange="SSE",
        start_date="20260101",
        end_date="20260131",
    )

    assert result.dataset == "stock.trade_cal.SSE"
    assert result.rows == 2
    assert store.has_trade_calendar("SSE")

    data = DuckDBMarketData(store).trade_calendar(
        exchange="SSE",
        start_date="20260102",
        end_date="20260102",
        fields=["exchange", "cal_date", "is_open"],
    )

    assert data.to_dict("records") == [
        {"exchange": "SSE", "cal_date": "20260102", "is_open": 1}
    ]


def test_duckdb_market_data_rejects_unknown_fields(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    sync_stock_basic(FakeProvider(), store)

    with pytest.raises(ValueError, match="Unknown parquet fields"):
        DuckDBMarketData(store).stock_basic(fields=["missing"])


def test_tushare_provider_requires_configured_token() -> None:
    provider = TushareProvider(token="replace-with-your-token")

    with pytest.raises(ValueError, match="Tushare token is not configured"):
        provider.fetch_stock_basic()
