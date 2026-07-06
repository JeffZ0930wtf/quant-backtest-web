from __future__ import annotations

import pandas as pd
import pytest

from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore


def test_daily_basic_path_and_existence(tmp_path) -> None:
    store = MarketDataStore(tmp_path)

    assert store.daily_basic_path("000001.SZ") == tmp_path / "stock" / "daily_basic" / "code=000001.SZ" / "data.parquet"
    assert store.has_daily_basic("000001.SZ") is False

    store.write_daily_basic(_daily_basic("000001.SZ", "20260102", total_mv=100.0), code="000001.SZ")

    assert store.has_daily_basic("000001.SZ") is True


def test_write_daily_basic_upserts_by_trade_date(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_basic(
        pd.DataFrame(
            [
                {"ts_code": "000001.SZ", "trade_date": "20260102", "total_mv": 100.0},
                {"ts_code": "000001.SZ", "trade_date": "20260105", "total_mv": 120.0},
            ]
        ),
        code="000001.SZ",
    )

    store.write_daily_basic(
        pd.DataFrame(
            [
                {"ts_code": "000001.SZ", "trade_date": "20260105", "total_mv": 125.0},
                {"ts_code": "000001.SZ", "trade_date": "20260103", "total_mv": 110.0},
            ]
        ),
        code="000001.SZ",
    )

    data = pd.read_parquet(store.daily_basic_path("000001.SZ"))

    assert data.to_dict("records") == [
        {"ts_code": "000001.SZ", "trade_date": "20260102", "total_mv": 100.0},
        {"ts_code": "000001.SZ", "trade_date": "20260103", "total_mv": 110.0},
        {"ts_code": "000001.SZ", "trade_date": "20260105", "total_mv": 125.0},
    ]


def test_write_daily_basic_overwrite_replaces_existing_file(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_basic(_daily_basic("000001.SZ", "20260102", total_mv=100.0), code="000001.SZ")

    store.write_daily_basic(
        _daily_basic("000001.SZ", "20260105", total_mv=120.0),
        code="000001.SZ",
        overwrite=True,
    )

    data = pd.read_parquet(store.daily_basic_path("000001.SZ"))

    assert data.to_dict("records") == [
        {"ts_code": "000001.SZ", "trade_date": "20260105", "total_mv": 120.0}
    ]


def test_upsert_daily_basic_batch_groups_by_ts_code(tmp_path) -> None:
    store = MarketDataStore(tmp_path)

    result = store.upsert_daily_basic_batch(
        pd.DataFrame(
            [
                {"ts_code": "000001.SZ", "trade_date": "20260102", "total_mv": 100.0},
                {"ts_code": "600000.SH", "trade_date": "20260102", "total_mv": 200.0},
                {"ts_code": "000001.SZ", "trade_date": "20260103", "total_mv": 110.0},
            ]
        )
    )

    assert result.files == 2
    assert result.rows == 3
    assert result.paths == [
        store.daily_basic_path("000001.SZ"),
        store.daily_basic_path("600000.SH"),
    ]
    assert pd.read_parquet(store.daily_basic_path("000001.SZ")).to_dict("records") == [
        {"ts_code": "000001.SZ", "trade_date": "20260102", "total_mv": 100.0},
        {"ts_code": "000001.SZ", "trade_date": "20260103", "total_mv": 110.0},
    ]


def test_upsert_daily_basic_batch_requires_ts_code(tmp_path) -> None:
    store = MarketDataStore(tmp_path)

    with pytest.raises(ValueError, match="daily basic batch data must include ts_code"):
        store.upsert_daily_basic_batch(pd.DataFrame([{"trade_date": "20260102"}]))


def test_duckdb_market_data_reads_daily_basic_with_filters_and_fields(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_basic(
        pd.DataFrame(
            [
                {"ts_code": "000001.SZ", "trade_date": "20260105", "total_mv": 120.0, "circ_mv": 80.0},
                {"ts_code": "000001.SZ", "trade_date": "20260102", "total_mv": 100.0, "circ_mv": 70.0},
                {"ts_code": "000001.SZ", "trade_date": "20260103", "total_mv": 110.0, "circ_mv": 75.0},
            ]
        ),
        code="000001.SZ",
        overwrite=True,
    )

    data = DuckDBMarketData(store).daily_basic(
        code="000001.SZ",
        start_date="20260103",
        end_date="20260105",
        fields=["trade_date", "circ_mv"],
    )

    assert data.to_dict("records") == [
        {"trade_date": "20260103", "circ_mv": 75.0},
        {"trade_date": "20260105", "circ_mv": 80.0},
    ]


def test_duckdb_market_data_returns_empty_daily_basic_for_missing_file(tmp_path) -> None:
    data = DuckDBMarketData(MarketDataStore(tmp_path)).daily_basic(code="000001.SZ")

    assert data.empty


def _daily_basic(code: str, trade_date: str, *, total_mv: float) -> pd.DataFrame:
    return pd.DataFrame([{"ts_code": code, "trade_date": trade_date, "total_mv": total_mv}])
