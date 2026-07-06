from __future__ import annotations

import pandas as pd
import pytest

from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.universe.models import UniverseDefinition
from app.universe.service import UniverseService


def test_manual_universe_normalizes_codes(tmp_path) -> None:
    result = UniverseService(DuckDBMarketData(MarketDataStore(tmp_path))).resolve(
        UniverseDefinition(type="manual", codes=["000001", "600000.SH"]),
        trade_date="20260702",
    )

    assert [asset.code for asset in result.assets] == ["000001.SZ", "600000.SH"]
    assert result.raw_count == 2
    assert result.filtered_count == 2
    assert result.warnings == []


def test_all_a_requires_stock_basic(tmp_path) -> None:
    with pytest.raises(ValueError, match="stock_basic is missing"):
        UniverseService(DuckDBMarketData(MarketDataStore(tmp_path))).resolve(
            UniverseDefinition(type="all_a"),
            trade_date="20260702",
        )


def test_all_a_local_data_only_filters_to_existing_daily_files(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_stock_basic(
        pd.DataFrame(
            [
                {"ts_code": "000001.SZ", "industry": "银行", "market": "主板", "exchange": "SZSE"},
                {"ts_code": "600000.SH", "industry": "银行", "market": "主板", "exchange": "SSE"},
            ]
        )
    )
    store.write_daily_bars(
        pd.DataFrame([{"trade_date": "20260702", "close": 1.0}]),
        asset_type="stock",
        code="000001.SZ",
    )

    result = UniverseService(DuckDBMarketData(store)).resolve(
        UniverseDefinition(type="all_a", industries=["银行"], max_universe_size=10),
        trade_date="20260702",
    )

    assert [asset.code for asset in result.assets] == ["000001.SZ"]
    assert result.raw_count == 2
    assert result.filtered_count == 1
    assert result.warnings == ["Skipped 1 assets without local daily bars."]
