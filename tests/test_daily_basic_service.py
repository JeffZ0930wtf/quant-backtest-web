from __future__ import annotations

from pathlib import Path

import pandas as pd

from app.data.daily_basic import DailyBasicService
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.market.scope import AssetRef, AssetType


def test_daily_basic_input_service_does_not_import_retired_factor_types() -> None:
    source = Path(DailyBasicService.__module__.replace(".", "/") + ".py")
    text = source.read_text(encoding="utf-8")
    assert "app.factors" not in text


def test_daily_basic_service_loads_exact_trade_date_snapshot(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_basic(
        pd.DataFrame(
            [
                {"ts_code": "000001.SZ", "trade_date": "20260702", "total_mv": 14000.0},
                {"ts_code": "000001.SZ", "trade_date": "20260703", "total_mv": 15000.0},
            ]
        ),
        code="000001.SZ",
    )
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")

    result = DailyBasicService(DuckDBMarketData(store)).load_for_assets(
        assets=[asset],
        trade_date="20260703",
        fields=["total_mv"],
    )

    assert result.data == {"stock:000001.SZ": {"total_mv": 15000.0}}
    assert result.warnings == []


def test_daily_basic_service_warns_when_exact_trade_date_is_missing(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_basic(
        pd.DataFrame([{"ts_code": "000001.SZ", "trade_date": "20260702", "total_mv": 14000.0}]),
        code="000001.SZ",
    )
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")

    result = DailyBasicService(DuckDBMarketData(store)).load_for_assets(
        assets=[asset],
        trade_date="20260703",
        fields=["total_mv"],
    )

    assert result.data == {}
    assert result.warnings == ["No daily basic data on 20260703 for asset: stock:000001.SZ"]
