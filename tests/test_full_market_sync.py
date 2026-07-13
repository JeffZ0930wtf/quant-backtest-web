from __future__ import annotations

import pandas as pd

from app.data.manifest import DataManifestService
from app.data.storage.parquet_store import MarketDataStore
from app.data.sync.full_market import (
    FullMarketDailyBasicSyncRequest,
    FullMarketDailySyncRequest,
    FullMarketSyncService,
)
from app.data.sync.runs import SyncRunStore


class FakeFullMarketProvider:
    def __init__(self) -> None:
        self.daily_calls: list[str] = []
        self.daily_basic_calls: list[str] = []

    def fetch_daily_by_trade_date(self, *, trade_date: str) -> pd.DataFrame:
        self.daily_calls.append(trade_date)
        return pd.DataFrame(
            [
                _raw_daily("000001.SZ", trade_date, 10.5),
                _raw_daily("600000.SH", trade_date, 8.5),
            ]
        )

    def fetch_daily_basic_by_trade_date(self, *, trade_date: str) -> pd.DataFrame:
        self.daily_basic_calls.append(trade_date)
        return pd.DataFrame(
            [
                _raw_daily_basic("000001.SZ", trade_date, 1.5),
                _raw_daily_basic("600000.SH", trade_date, 2.5),
            ]
        )


def test_full_market_daily_sync_fetches_by_trade_date_and_updates_manifest_and_run_store(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    _write_calendar(store, ["20260102", "20260105"])
    provider = FakeFullMarketProvider()

    result = FullMarketSyncService(provider=provider, store=store).sync_daily(
        FullMarketDailySyncRequest(start_date="20260102", end_date="20260105", sleep_seconds=0)
    )

    assert provider.daily_calls == ["20260102", "20260105"]
    assert result.dataset == "stock.daily"
    assert result.requested_count == 2
    assert result.row_count == 4
    assert result.success_count == 2
    assert store.has_daily_bars("stock", "000001.SZ")
    assert store.has_daily_bars("stock", "600000.SH")
    manifest = DataManifestService(store).load()
    assert manifest.assets["000001.SZ"]["daily"].first == "20260102"
    assert SyncRunStore(tmp_path).list()[0].dataset == "stock.daily"


def test_full_market_daily_basic_range_sync_writes_all_trade_dates(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    _write_calendar(store, ["20260102", "20260105"])
    provider = FakeFullMarketProvider()

    result = FullMarketSyncService(provider=provider, store=store).sync_daily_basic(
        FullMarketDailyBasicSyncRequest(start_date="20260102", end_date="20260105", sleep_seconds=0)
    )

    assert provider.daily_basic_calls == ["20260102", "20260105"]
    assert result.dataset == "stock.daily_basic"
    assert result.row_count == 4
    assert store.has_daily_basic("000001.SZ")
    assert store.has_daily_basic("600000.SH")
    manifest = DataManifestService(store).load()
    assert manifest.assets["600000.SH"]["daily_basic"].last == "20260105"


def test_full_market_daily_dry_run_does_not_call_provider_or_write_files(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    _write_calendar(store, ["20260102", "20260105"])
    provider = FakeFullMarketProvider()

    payload = FullMarketSyncService(provider=provider, store=store).dry_run_daily(
        FullMarketDailySyncRequest(start_date="20260102", end_date="20260105")
    )

    assert payload["dataset"] == "stock.daily"
    assert payload["mode"] == "dry_run"
    assert payload["trade_day_count"] == 2
    assert payload["estimate"]["request_count"] == 2
    assert payload["estimate"]["estimated_storage_mb"] > 0
    assert provider.daily_calls == []
    assert not (tmp_path / "manifest.json").exists()


def _write_calendar(store: MarketDataStore, dates: list[str]) -> None:
    store.write_trade_calendar(
        pd.DataFrame(
            [
                {
                    "exchange": "SSE",
                    "cal_date": trade_date,
                    "is_open": 1,
                    "pretrade_date": None,
                }
                for trade_date in dates
            ]
        )
    )


def _raw_daily(code: str, trade_date: str, close: float) -> dict[str, object]:
    return {
        "ts_code": code,
        "trade_date": trade_date,
        "open": close,
        "high": close,
        "low": close,
        "close": close,
        "vol": 1.0,
        "amount": 10.0,
    }


def _raw_daily_basic(code: str, trade_date: str, total_mv: float) -> dict[str, object]:
    return {
        "ts_code": code,
        "trade_date": trade_date,
        "total_mv": total_mv,
        "circ_mv": total_mv,
        "total_share": 2.0,
    }
