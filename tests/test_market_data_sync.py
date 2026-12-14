from __future__ import annotations

import pandas as pd
import pytest

from app.data.providers.tushare_provider import TushareProvider
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.data.sync.market_data import (
    _normalize_daily_basic,
    sync_daily_basic_by_trade_date,
    sync_index_daily,
    sync_sector_daily,
    sync_stock_basic,
    sync_stock_daily_basic,
    sync_stock_daily,
    sync_trade_calendar,
)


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

    def fetch_stock_daily(
        self,
        *,
        ts_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        return _daily_frame(ts_code)

    def fetch_index_daily(
        self,
        *,
        index_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        return _daily_frame(index_code)

    def fetch_sector_daily(
        self,
        *,
        sector_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        return _daily_frame(sector_code)

    def fetch_stock_daily_basic(
        self,
        *,
        ts_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "ts_code": ts_code,
                    "trade_date": "20260102",
                    "total_mv": 1.5,
                    "circ_mv": 1.0,
                    "total_share": 2.0,
                    "float_share": 1.2,
                    "free_share": 1.0,
                    "turnover_rate": 2.5,
                }
            ]
        )

    def fetch_daily_basic_by_trade_date(
        self,
        *,
        trade_date: str,
    ) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "ts_code": "000001.SZ",
                    "trade_date": trade_date,
                    "total_mv": 1.5,
                    "circ_mv": 1.0,
                    "total_share": 2.0,
                },
                {
                    "ts_code": "600000.SH",
                    "trade_date": trade_date,
                    "total_mv": 2.5,
                    "circ_mv": 2.0,
                    "total_share": 3.0,
                },
            ]
        )


class FakeTushareClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, str | None]] = []

    def daily(self, **kwargs) -> pd.DataFrame:
        self.calls.append(kwargs)
        return pd.DataFrame([{"ts_code": "000001.SZ", "trade_date": kwargs.get("trade_date", "20260102")}])

    def daily_basic(self, **kwargs) -> pd.DataFrame:
        self.calls.append(kwargs)
        return pd.DataFrame([{"ts_code": kwargs.get("ts_code", "000001.SZ"), "trade_date": kwargs.get("trade_date", "20260102")}])


def _daily_frame(code: str) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "ts_code": code,
                "trade_date": "20260102",
                "open": 10.0,
                "high": 11.0,
                "low": 9.8,
                "close": 10.5,
                "pre_close": 9.9,
                "change": 0.6,
                "pct_chg": 6.06,
                "vol": 1000.0,
                "amount": 10500.0,
            },
            {
                "ts_code": code,
                "trade_date": "20260105",
                "open": 10.5,
                "high": 10.8,
                "low": 10.1,
                "close": 10.2,
                "pre_close": 10.5,
                "change": -0.3,
                "pct_chg": -2.86,
                "vol": 900.0,
                "amount": 9180.0,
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


def test_tushare_stock_basic_default_fields_include_universe_filters() -> None:
    fields = TushareProvider(token="token").fetch_stock_basic.__kwdefaults__["fields"]

    for expected in ["exchange", "list_status", "delist_date", "is_hs"]:
        assert expected in fields.split(",")


def test_write_stock_basic_deduplicates_by_ts_code_keep_last(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_stock_basic(
        pd.DataFrame(
            [
                {"ts_code": "000001.SZ", "name": "旧名称"},
                {"ts_code": "000001.SZ", "name": "新名称"},
                {"ts_code": "600000.SH", "name": "浦发银行"},
            ]
        )
    )

    data = DuckDBMarketData(store).stock_basic(fields=["ts_code", "name"])

    assert data.to_dict("records") == [
        {"ts_code": "000001.SZ", "name": "新名称"},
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


@pytest.mark.parametrize(
    ("sync_func", "asset_type", "code", "kwargs"),
    [
        (sync_stock_daily, "stock", "000001.SZ", {"ts_code": "000001.SZ"}),
        (sync_index_daily, "index", "000001.SH", {"index_code": "000001.SH"}),
        (sync_sector_daily, "sector", "801010.SI", {"sector_code": "801010.SI"}),
    ],
)
def test_sync_daily_history_for_supported_asset_types(
    tmp_path,
    sync_func,
    asset_type,
    code,
    kwargs,
) -> None:
    store = MarketDataStore(tmp_path)
    result = sync_func(
        FakeProvider(),
        store,
        start_date="20260101",
        end_date="20260131",
        **kwargs,
    )

    assert result.dataset == f"{asset_type}.daily.{code}"
    assert result.rows == 2
    assert store.has_daily_bars(asset_type, code)

    data = DuckDBMarketData(store).history(
        asset_type=asset_type,
        code=code,
        start_date="20260103",
        end_date="20260131",
        fields=["ts_code", "trade_date", "close"],
    )

    assert data.to_dict("records") == [
        {"ts_code": code, "trade_date": "20260105", "close": 10.2}
    ]


def test_tushare_provider_requires_configured_token() -> None:
    provider = TushareProvider(token="replace-with-your-token")

    with pytest.raises(ValueError, match="Tushare token 未配置"):
        provider.fetch_stock_basic()


def test_tushare_provider_fetches_single_stock_daily_basic() -> None:
    client = FakeTushareClient()
    provider = TushareProvider(token="token", client=client)

    data = provider.fetch_stock_daily_basic(
        ts_code="000001.SZ",
        start_date="20260101",
        end_date="20260131",
        fields="ts_code,trade_date,total_mv",
    )

    assert data.to_dict("records") == [{"ts_code": "000001.SZ", "trade_date": "20260102"}]
    assert client.calls == [
        {
            "ts_code": "000001.SZ",
            "start_date": "20260101",
            "end_date": "20260131",
            "fields": "ts_code,trade_date,total_mv",
        }
    ]


def test_tushare_provider_fetches_daily_basic_by_trade_date() -> None:
    client = FakeTushareClient()
    provider = TushareProvider(token="token", client=client)

    provider.fetch_daily_basic_by_trade_date(
        trade_date="20260102",
        fields="ts_code,trade_date,total_mv",
    )

    assert client.calls == [
        {
            "trade_date": "20260102",
            "fields": "ts_code,trade_date,total_mv",
        }
    ]


def test_tushare_provider_fetches_daily_by_trade_date() -> None:
    client = FakeTushareClient()
    provider = TushareProvider(token="token", client=client)

    provider.fetch_daily_by_trade_date(
        trade_date="20260102",
        fields="ts_code,trade_date,close",
    )

    assert client.calls == [
        {
            "trade_date": "20260102",
            "fields": "ts_code,trade_date,close",
        }
    ]


def test_normalize_daily_basic_converts_market_value_and_share_units() -> None:
    data = _normalize_daily_basic(
        pd.DataFrame(
            [
                {
                    "ts_code": "000001.SZ",
                    "trade_date": 20260102,
                    "total_mv": 1.5,
                    "circ_mv": 1.0,
                    "total_share": 2.0,
                    "float_share": 1.2,
                    "free_share": 1.0,
                    "turnover_rate": 2.5,
                }
            ]
        )
    )

    assert data.to_dict("records") == [
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260102",
            "total_mv": 15000.0,
            "circ_mv": 10000.0,
            "total_share": 20000.0,
            "float_share": 12000.0,
            "free_share": 10000.0,
            "turnover_rate": 2.5,
        }
    ]


def test_sync_stock_daily_basic_normalizes_and_writes_daily_basic(tmp_path) -> None:
    store = MarketDataStore(tmp_path)

    result = sync_stock_daily_basic(
        FakeProvider(),
        store,
        ts_code="000001.SZ",
        start_date="20260101",
        end_date="20260131",
    )

    assert result.dataset == "stock.daily_basic.000001.SZ"
    assert result.rows == 1
    assert result.path == store.daily_basic_path("000001.SZ")
    assert DuckDBMarketData(store).daily_basic(code="000001.SZ").to_dict("records") == [
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260102",
            "total_mv": 15000.0,
            "circ_mv": 10000.0,
            "total_share": 20000.0,
            "float_share": 12000.0,
            "free_share": 10000.0,
            "turnover_rate": 2.5,
        }
    ]


def test_sync_daily_basic_by_trade_date_groups_and_writes_batch(tmp_path) -> None:
    store = MarketDataStore(tmp_path)

    result = sync_daily_basic_by_trade_date(
        FakeProvider(),
        store,
        trade_date="20260102",
    )

    assert result.dataset == "stock.daily_basic.20260102"
    assert result.rows == 2
    assert result.path == tmp_path / "stock" / "daily_basic"
    assert DuckDBMarketData(store).daily_basic(code="000001.SZ").to_dict("records") == [
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260102",
            "total_mv": 15000.0,
            "circ_mv": 10000.0,
            "total_share": 20000.0,
        }
    ]
    assert DuckDBMarketData(store).daily_basic(code="600000.SH").to_dict("records") == [
        {
            "ts_code": "600000.SH",
            "trade_date": "20260102",
            "total_mv": 25000.0,
            "circ_mv": 20000.0,
            "total_share": 30000.0,
        }
    ]
