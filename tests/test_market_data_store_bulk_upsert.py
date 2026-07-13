from __future__ import annotations

import pandas as pd
import pytest

from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore


def test_bulk_upsert_daily_bars_groups_by_ts_code(tmp_path) -> None:
    store = MarketDataStore(tmp_path)

    result = store.bulk_upsert_daily_bars(
        pd.DataFrame(
            [
                _daily_row("000001.SZ", "20260102", 10.5),
                _daily_row("600000.SH", "20260102", 8.5),
            ]
        )
    )

    assert result.rows == 2
    assert result.files == 2
    assert DuckDBMarketData(store).history(asset_type="stock", code="000001.SZ").to_dict("records") == [
        _daily_row("000001.SZ", "20260102", 10.5)
    ]
    assert DuckDBMarketData(store).history(asset_type="stock", code="600000.SH").to_dict("records") == [
        _daily_row("600000.SH", "20260102", 8.5)
    ]


def test_bulk_upsert_daily_bars_keeps_last_duplicate_trade_date(tmp_path) -> None:
    store = MarketDataStore(tmp_path)

    store.bulk_upsert_daily_bars(
        pd.DataFrame(
            [
                _daily_row("000001.SZ", "20260102", 10.5),
                _daily_row("000001.SZ", "20260102", 10.8),
            ]
        )
    )

    data = DuckDBMarketData(store).history(asset_type="stock", code="000001.SZ", fields=["trade_date", "close"])

    assert data.to_dict("records") == [{"trade_date": "20260102", "close": 10.8}]


def test_bulk_upsert_daily_basic_requires_ts_code(tmp_path) -> None:
    store = MarketDataStore(tmp_path)

    with pytest.raises(ValueError, match="daily basic batch data must include ts_code"):
        store.bulk_upsert_daily_basic(pd.DataFrame([{"trade_date": "20260102"}]))


def _daily_row(code: str, trade_date: str, close: float) -> dict[str, object]:
    return {
        "ts_code": code,
        "trade_date": trade_date,
        "open": close,
        "high": close,
        "low": close,
        "close": close,
        "volume": 10000.0,
        "amount": 100000.0,
    }
