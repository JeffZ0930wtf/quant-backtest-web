from __future__ import annotations

import pandas as pd

from app.data.availability import DataAvailabilityService
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.data.sync.scope_sync import ScopeSyncService
from app.market.scope import AssetRef, MarketScope


class FakeProvider:
    def fetch_stock_daily(
        self,
        *,
        ts_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        return _bars(ts_code, start_date or "20260102", end_date or "20260105")

    def fetch_index_daily(
        self,
        *,
        index_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        return _bars(index_code, start_date or "20260102", end_date or "20260105")

    def fetch_sector_daily(
        self,
        *,
        sector_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        return _bars(sector_code, start_date or "20260102", end_date or "20260105")


def test_availability_reports_missing_asset(tmp_path) -> None:
    scope = MarketScope(
        assets=[AssetRef.parse("stock:000001.SZ")],
        start_date="20260101",
        end_date="20260131",
    )

    result = DataAvailabilityService(DuckDBMarketData(MarketDataStore(tmp_path))).check(scope)

    assert result["stock:000001.SZ"].model_dump(mode="json") == {
        "asset": {"asset_type": "stock", "code": "000001.SZ"},
        "exists": False,
        "rows": 0,
        "start_date": None,
        "end_date": None,
        "requested_start_date": "20260101",
        "requested_end_date": "20260131",
        "covers_requested_range": False,
    }


def test_availability_reports_covered_range(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(_bars("000001.SZ", "20260101", "20260131"), asset_type="stock", code="000001.SZ")
    scope = MarketScope(
        assets=[AssetRef.parse("stock:000001.SZ")],
        start_date="20260102",
        end_date="20260130",
    )

    result = DataAvailabilityService(DuckDBMarketData(store)).check(scope)

    availability = result["stock:000001.SZ"]
    assert availability.exists is True
    assert availability.rows == 2
    assert availability.start_date == "20260101"
    assert availability.end_date == "20260131"
    assert availability.covers_requested_range is True


def test_availability_reports_range_gap(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(_bars("000001.SZ", "20260105", "20260120"), asset_type="stock", code="000001.SZ")
    scope = MarketScope(
        assets=[AssetRef.parse("stock:000001.SZ")],
        start_date="20260101",
        end_date="20260131",
    )

    result = DataAvailabilityService(DuckDBMarketData(store)).check(scope)

    assert result["stock:000001.SZ"].covers_requested_range is False


def test_availability_uses_trade_calendar_for_requested_bounds(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_trade_calendar(
        pd.DataFrame(
            [
                {"exchange": "SSE", "cal_date": "20260101", "is_open": 0},
                {"exchange": "SSE", "cal_date": "20260102", "is_open": 1},
                {"exchange": "SSE", "cal_date": "20260131", "is_open": 0},
                {"exchange": "SSE", "cal_date": "20260130", "is_open": 1},
            ]
        ),
        exchange="SSE",
    )
    store.write_daily_bars(_bars("000001.SZ", "20260102", "20260130"), asset_type="stock", code="000001.SZ")
    scope = MarketScope(
        assets=[AssetRef.parse("stock:000001.SZ")],
        start_date="20260101",
        end_date="20260131",
    )

    result = DataAvailabilityService(DuckDBMarketData(store)).check(scope)

    assert result["stock:000001.SZ"].covers_requested_range is True

def test_scope_sync_downloads_missing_asset(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    scope = MarketScope(
        assets=[AssetRef.parse("stock:000001.SZ")],
        start_date="20260101",
        end_date="20260131",
    )

    result = ScopeSyncService(provider=FakeProvider(), store=store).ensure(scope)

    sync_result = result["stock:000001.SZ"]
    assert sync_result.synced is True
    assert sync_result.before.exists is False
    assert sync_result.after.exists is True
    assert sync_result.after.covers_requested_range is True
    assert sync_result.sync_result is not None
    assert sync_result.sync_result.dataset == "stock.daily.000001.SZ"


def test_scope_sync_skips_covered_asset(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(_bars("000001.SZ", "20260101", "20260131"), asset_type="stock", code="000001.SZ")
    scope = MarketScope(
        assets=[AssetRef.parse("stock:000001.SZ")],
        start_date="20260102",
        end_date="20260130",
    )

    result = ScopeSyncService(provider=FakeProvider(), store=store).ensure(scope)

    sync_result = result["stock:000001.SZ"]
    assert sync_result.synced is False
    assert sync_result.sync_result is None
    assert sync_result.after.covers_requested_range is True


def test_scope_sync_supports_multiple_asset_types(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    scope = MarketScope(
        assets=[
            AssetRef.parse("stock:000001.SZ"),
            AssetRef.parse("index:000001.SH"),
            AssetRef.parse("sector:801010.SI"),
        ],
        start_date="20260101",
        end_date="20260131",
    )

    result = ScopeSyncService(provider=FakeProvider(), store=store).ensure(scope)

    assert set(result) == {"stock:000001.SZ", "index:000001.SH", "sector:801010.SI"}
    assert all(item.synced for item in result.values())
    assert all(item.after.covers_requested_range for item in result.values())


def _bars(code: str, start_date: str, end_date: str) -> pd.DataFrame:
    return pd.DataFrame(
        [
            _bar(code, start_date, 10.5),
            _bar(code, end_date, 10.2),
        ]
    )


def _bar(code: str, trade_date: str, close: float) -> dict[str, object]:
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

