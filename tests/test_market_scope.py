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


@pytest.mark.parametrize("value", ["unknown:000001.SZ", "stock:"])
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
            "raw_close": 10.2,
        }
    ]
    assert result["index:000001.SH"].to_dict("records") == [
        {
            "ts_code": "000001.SH",
            "trade_date": "20260105",
            "close": 10.2,
            "raw_close": 10.2,
        }
    ]


def test_market_history_service_reports_unsupported_frequency(tmp_path) -> None:
    scope = MarketScope(
        assets=[AssetRef.parse("stock:000001.SZ")],
        frequency=Frequency.WEEKLY,
    )

    with pytest.raises(ValueError, match="Unsupported frequency"):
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


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("512100", "etf:512100.SH"),
        ("510500", "etf:510500.SH"),
        ("159915", "etf:159915.SZ"),
        ("512100.SH", "etf:512100.SH"),
        ("etf:159915", "etf:159915.SZ"),
    ],
)
def test_etf_asset_ref_normalizes_codes(code: str, expected: str) -> None:
    assert AssetRef(asset_type="etf", code=code).key == expected


@pytest.mark.parametrize("code", ["430047", "51210", "512100.BJ", "abc123"])
def test_etf_asset_ref_rejects_invalid_codes(code: str) -> None:
    with pytest.raises(ValidationError):
        AssetRef(asset_type="etf", code=code)


@pytest.mark.parametrize(
    ("adjust", "expected_close"),
    [(AdjustMode.HFQ, [10.5, 20.4]), (AdjustMode.QFQ, [5.25, 10.2])],
)
def test_market_history_service_applies_adjustment(
    tmp_path,
    adjust: AdjustMode,
    expected_close: list[float],
) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(_adjusted_bars("512100.SH"), asset_type="etf", code="512100.SH")
    scope = MarketScope(
        assets=[AssetRef(asset_type="etf", code="512100")],
        adjust=adjust,
    )

    frame = MarketHistoryService(DuckDBMarketData(store)).query(scope)["etf:512100.SH"]

    assert frame["close"].tolist() == pytest.approx(expected_close)
    assert frame["raw_close"].tolist() == pytest.approx([10.5, 10.2])
    assert frame["open"].tolist() == pytest.approx([float(value) for value in expected_close])


def test_market_history_service_adjustment_without_factor_is_identity(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(_bars("000001.SZ"), asset_type="stock", code="000001.SZ")
    scope = MarketScope(
        assets=[AssetRef.parse("stock:000001.SZ")],
        adjust=AdjustMode.HFQ,
    )

    frame = MarketHistoryService(DuckDBMarketData(store)).query(scope)["stock:000001.SZ"]

    assert frame["close"].tolist() == [10.5, 10.2]
    assert frame["raw_close"].tolist() == [10.5, 10.2]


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


def _adjusted_bars(code: str) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "ts_code": code,
                "trade_date": "20260102",
                "open": 10.5,
                "high": 10.5,
                "low": 10.5,
                "close": 10.5,
                "volume": 100.0,
                "amount": 1000.0,
                "adj_factor": 1.0,
            },
            {
                "ts_code": code,
                "trade_date": "20260105",
                "open": 10.2,
                "high": 10.2,
                "low": 10.2,
                "close": 10.2,
                "volume": 200.0,
                "amount": 2000.0,
                "adj_factor": 2.0,
            },
        ]
    )
