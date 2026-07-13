from __future__ import annotations

import json

import pandas as pd

from app.data.manifest import DataManifestService
from app.data.storage.parquet_store import MarketDataStore


def test_manifest_load_returns_default_structure_when_missing(tmp_path) -> None:
    manifest = DataManifestService(MarketDataStore(tmp_path)).load()

    assert manifest.manifest_version == 1
    assert manifest.schema_version == 1
    assert manifest.assets == {}


def test_manifest_updates_asset_dataset_from_parquet(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(_daily("000001.SZ", ["20260102", "20260105"]), asset_type="stock", code="000001.SZ")
    service = DataManifestService(store)

    entry = service.update_asset_dataset("000001.SZ", "daily", store.daily_bars_path("stock", "000001.SZ"))
    manifest = service.load()

    assert entry.first == "20260102"
    assert entry.last == "20260105"
    assert entry.count == 2
    assert manifest.assets["000001.SZ"]["daily"].first == "20260102"


def test_manifest_covers_range_and_has_trade_date(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(_daily("000001.SZ", ["20260102", "20260105"]), asset_type="stock", code="000001.SZ")
    service = DataManifestService(store)
    service.update_asset_dataset("000001.SZ", "daily", store.daily_bars_path("stock", "000001.SZ"))

    assert service.covers_range("000001.SZ", "daily", "20260102", "20260105") is True
    assert service.covers_range("000001.SZ", "daily", "20260101", "20260105") is False
    assert service.has_trade_date("000001.SZ", "daily", "20260105") is True
    assert service.has_trade_date("000001.SZ", "daily", "20260103") is False


def test_manifest_rebuild_scans_daily_and_daily_basic(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(_daily("000001.SZ", ["20260102"]), asset_type="stock", code="000001.SZ")
    store.write_daily_basic(_daily_basic("000001.SZ", ["20260102", "20260105"]), code="000001.SZ")

    manifest = DataManifestService(store).rebuild()

    assert manifest.assets["000001.SZ"]["daily"].count == 1
    assert manifest.assets["000001.SZ"]["daily_basic"].count == 2


def test_manifest_batch_commit_writes_once_after_updates(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(_daily("000001.SZ", ["20260102"]), asset_type="stock", code="000001.SZ")
    store.write_daily_basic(_daily_basic("600000.SH", ["20260105"]), code="600000.SH")
    service = DataManifestService(store)

    batch = service.begin_batch()
    batch.update_asset_dataset("000001.SZ", "daily", store.daily_bars_path("stock", "000001.SZ"))
    batch.update_asset_dataset("600000.SH", "daily_basic", store.daily_basic_path("600000.SH"))

    assert not service.manifest_path.exists()

    batch.commit()
    payload = json.loads(service.manifest_path.read_text(encoding="utf-8"))

    assert set(payload["assets"]) == {"000001.SZ", "600000.SH"}


def _daily(code: str, trade_dates: list[str]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "ts_code": code,
                "trade_date": trade_date,
                "open": 10.0,
                "high": 10.0,
                "low": 10.0,
                "close": 10.0,
                "volume": 10000.0,
                "amount": 100000.0,
            }
            for trade_date in trade_dates
        ]
    )


def _daily_basic(code: str, trade_dates: list[str]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "ts_code": code,
                "trade_date": trade_date,
                "total_mv": 10000.0,
            }
            for trade_date in trade_dates
        ]
    )
