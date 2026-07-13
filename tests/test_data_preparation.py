from __future__ import annotations

import pandas as pd

from app.data.preparation import DataPreparationService
from app.data.storage.parquet_store import MarketDataStore
from app.market.scope import AssetRef, MarketScope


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
                {"exchange": exchange, "cal_date": "20260130", "is_open": 1},
                {"exchange": exchange, "cal_date": "20260131", "is_open": 0},
            ]
        )

    def fetch_stock_daily(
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
                    "trade_date": start_date or "20260101",
                    "open": 10.0,
                    "high": 10.5,
                    "low": 9.8,
                    "close": 10.5,
                    "volume": 10000.0,
                    "amount": 100000.0,
                },
                {
                    "ts_code": ts_code,
                    "trade_date": end_date or "20260131",
                    "open": 11.0,
                    "high": 11.5,
                    "low": 10.8,
                    "close": 11.5,
                    "volume": 12000.0,
                    "amount": 138000.0,
                },
            ]
        )

    def fetch_index_daily(self, *, index_code: str, start_date: str | None = None, end_date: str | None = None):
        raise AssertionError("index sync should not be used in these tests")

    def fetch_sector_daily(self, *, sector_code: str, start_date: str | None = None, end_date: str | None = None):
        raise AssertionError("sector sync should not be used in these tests")


class EmptyProvider(FakeProvider):
    def fetch_stock_daily(
        self,
        *,
        ts_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        return pd.DataFrame()


class FailingProvider(FakeProvider):
    def fetch_stock_daily(
        self,
        *,
        ts_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        raise ValueError("Tushare token is not configured")


def test_prepare_skips_sync_when_local_data_covers_scope(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(_bars("000001.SZ"), asset_type="stock", code="000001.SZ")
    scope = _scope("000001.SZ")

    result = DataPreparationService(provider=FailingProvider(), store=store).prepare(scope)

    prepared = result["stock:000001.SZ"]
    assert prepared.status == "ready"
    assert prepared.synced is False
    assert prepared.message == "local data covers requested range"


def test_prepare_syncs_missing_stock_data(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    scope = _scope("000001.SZ")

    result = DataPreparationService(provider=FakeProvider(), store=store).prepare(scope)

    prepared = result["stock:000001.SZ"]
    assert prepared.status == "ready"
    assert prepared.synced is True
    assert prepared.sync_rows == 2
    assert prepared.after.exists is True
    assert prepared.after.covers_requested_range is True


def test_prepare_syncs_calendar_before_checking_non_trading_end_date(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(
        pd.DataFrame(
            [
                _bar("600000.SH", "20260101", 10.5),
                _bar("600000.SH", "20260130", 11.5),
            ]
        ),
        asset_type="stock",
        code="600000.SH",
    )
    scope = _scope("600000.SH")

    result = DataPreparationService(provider=FakeProvider(), store=store).prepare(scope)

    prepared = result["stock:600000.SH"]
    assert prepared.status == "ready"
    assert prepared.synced is False
    assert prepared.before.covers_requested_range is True


def test_prepare_reports_missing_when_provider_returns_empty_data(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    scope = _scope("000001.SZ")

    result = DataPreparationService(provider=EmptyProvider(), store=store).prepare(scope)

    prepared = result["stock:000001.SZ"]
    assert prepared.status == "missing"
    assert prepared.synced is True
    assert prepared.sync_rows == 0
    assert prepared.after.exists is False
    assert prepared.message == "market data is still missing after sync"


def test_prepare_reports_sync_failed_when_provider_raises(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    scope = _scope("000001.SZ")

    result = DataPreparationService(provider=FailingProvider(), store=store).prepare(scope)

    prepared = result["stock:000001.SZ"]
    assert prepared.status == "sync_failed"
    assert prepared.synced is False
    assert prepared.sync_rows == 0
    assert prepared.after.exists is False
    assert prepared.message == "Tushare token is not configured"


def _scope(code: str) -> MarketScope:
    return MarketScope(
        assets=[AssetRef.parse(code)],
        start_date="20260101",
        end_date="20260131",
    )


def _bars(code: str) -> pd.DataFrame:
    return pd.DataFrame(
        [
            _bar(code, "20260101", 10.5),
            _bar(code, "20260131", 11.5),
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
