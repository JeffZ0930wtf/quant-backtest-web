from __future__ import annotations

import pandas as pd
import pytest
from pydantic import ValidationError

from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.market.history import MarketHistoryService
from app.market.scope import AdjustMode, AssetRef, Frequency, MarketScope


def test_asset_ref_parses_cli_format() -> None:
    asset = AssetRef.parse("stock:000001.SZ")

    assert asset.asset_type == "stock"
    assert asset.code == "000001.SZ"
    assert asset.key == "stock:000001.SZ"


@pytest.mark.parametrize("value", ["000001.SZ", "unknown:000001.SZ", "stock:"])
def test_asset_ref_rejects_invalid_cli_format(value: str) -> None:
    with pytest.raises((ValueError, ValidationError)):
        AssetRef.parse(value)


def test_market_scope_requires_valid_date_range() -> None:
    with pytest.raises(ValidationError, match="start_date must be earlier"):
        MarketScope(
            assets=[AssetRef.parse("stock:000001.SZ")],
            start_date="20260131",
            end_date="20260101",
        )


def test_market_history_service_queries_multiple_assets(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(
        _bars("000001.SZ"),
        asset_type="stock",
        code="000001.SZ",
    )
    store.write_daily_bars(
        _bars("000001.SH"),
        asset_type="index",
        code="000001.SH",
    )
    scope = MarketScope(
        assets=[AssetRef.parse("stock:000001.SZ"), AssetRef.parse("index:000001.SH")],
        start_date="20260103",
        end_date="20260131",
    )

    result = MarketHistoryService(DuckDBMarketData(store)).query(scope)

    assert set(result) == {"stock:000001.SZ", "index:000001.SH"}
    assert result["stock:000001.SZ"].to_dict("records") == [
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260105",
            "close": 10.2,
        }
    ]
    assert result["index:000001.SH"].to_dict("records") == [
        {
            "ts_code": "000001.SH",
            "trade_date": "20260105",
            "close": 10.2,
        }
    ]


@pytest.mark.parametrize(
    ("frequency", "adjust", "message"),
    [
        (Frequency.WEEKLY, AdjustMode.NONE, "Unsupported frequency"),
        (Frequency.DAILY, AdjustMode.QFQ, "Unsupported adjust mode"),
    ],
)
def test_market_history_service_reports_unsupported_scope_options(
    tmp_path,
    frequency: Frequency,
    adjust: AdjustMode,
    message: str,
) -> None:
    scope = MarketScope(
        assets=[AssetRef.parse("stock:000001.SZ")],
        frequency=frequency,
        adjust=adjust,
    )

    with pytest.raises(ValueError, match=message):
        MarketHistoryService(DuckDBMarketData(MarketDataStore(tmp_path))).query(scope)


def test_strategy_example_must_use_market_scope(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(_bars("000001.SZ"), asset_type="stock", code="000001.SZ")
    scope = MarketScope(
        assets=[AssetRef.parse("stock:000001.SZ")],
        start_date="20260101",
        end_date="20260131",
    )
    market_data = MarketHistoryService(DuckDBMarketData(store)).query(scope)

    result = _buy_and_hold_example(scope, market_data)

    assert result == {
        "scope_start": "20260101",
        "scope_end": "20260131",
        "asset_count": 1,
        "first_close": 10.5,
        "last_close": 10.2,
    }


def _buy_and_hold_example(
    scope: MarketScope,
    market_data: dict[str, pd.DataFrame],
) -> dict[str, object]:
    first_asset = scope.assets[0].key
    data = market_data[first_asset]
    return {
        "scope_start": scope.start_date,
        "scope_end": scope.end_date,
        "asset_count": len(scope.assets),
        "first_close": data.iloc[0]["close"],
        "last_close": data.iloc[-1]["close"],
    }


def _bars(code: str) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"ts_code": code, "trade_date": "20260102", "close": 10.5},
            {"ts_code": code, "trade_date": "20260105", "close": 10.2},
        ]
    )
