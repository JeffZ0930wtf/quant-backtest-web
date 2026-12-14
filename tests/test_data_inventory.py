from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from app.data.coverage import DataCoverageService
from app.data.coverage_index import CoverageIndex
from app.data.storage.parquet_store import MarketDataStore


def _inventory_api():
    try:
        from app.data.inventory import invalidate_inventory, scan_inventory
    except ImportError as exc:
        pytest.fail(f"shared inventory API should be available: {exc}")
    return scan_inventory, invalidate_inventory


def _bars(code: str, dates: list[str], *, price: float = 10.0) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "ts_code": code,
                "trade_date": day,
                "open": price,
                "high": price,
                "low": price,
                "close": price,
                "volume": 10000.0,
                "amount": 100000.0,
            }
            for day in dates
        ]
    )


def test_inventory_scans_supported_layouts_with_deterministic_metadata(tmp_path: Path) -> None:
    scan_inventory, _ = _inventory_api()
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(_bars("000001.SZ", ["20260102", "20260105"]), asset_type="stock", code="000001.SZ")
    store.write_daily_bars(_bars("510300.SH", ["20260103"]), asset_type="etf", code="510300.SH")
    store.write_daily_bars(_bars("000300.SH", ["20260104"]), asset_type="index", code="000300.SH")
    store.write_daily_basic(
        pd.DataFrame([{"ts_code": "000001.SZ", "trade_date": "20260105", "total_mv": 12.0}]),
        code="000001.SZ",
    )

    snapshot = scan_inventory(tmp_path)
    again = scan_inventory(tmp_path)

    assert snapshot.signature == again.signature
    assert snapshot.entries == again.entries
    assert [entry.relative_path for entry in snapshot.entries] == sorted(
        entry.relative_path for entry in snapshot.entries
    )
    rows = {entry.relative_path: entry for entry in snapshot.entries}
    daily = rows["stock/daily/code=000001.SZ/data.parquet"]
    assert (daily.asset_type, daily.code, daily.kind) == ("stock", "000001.SZ", "daily")
    assert (daily.rows, daily.start_date, daily.end_date) == (2, "20260102", "20260105")
    assert daily.size > 0 and daily.mtime_ns > 0
    assert {"ts_code", "trade_date", "volume", "amount"} <= set(daily.columns)
    assert rows["etf/daily/code=510300.SH/data.parquet"].asset_type == "etf"
    assert rows["index/daily/code=000300.SH/data.parquet"].asset_type == "index"
    assert rows["stock/daily_basic/code=000001.SZ/data.parquet"].kind == "daily_basic"
    projection = snapshot.to_dict()
    assert projection["signature"] == snapshot.signature
    assert any(item["relative_path"] == daily.relative_path for item in projection["entries"])


def test_same_path_update_refreshes_inventory_and_public_coverage(tmp_path: Path) -> None:
    scan_inventory, _ = _inventory_api()
    store = MarketDataStore(tmp_path)
    path = store.daily_bars_path("stock", "000001.SZ")
    store.write_daily_bars(_bars("000001.SZ", ["20260102", "20260105"]), asset_type="stock", code="000001.SZ")
    code_dirs_before = list((tmp_path / "stock" / "daily").glob("code=*"))
    before = scan_inventory(tmp_path)
    index = CoverageIndex(tmp_path)
    before_payload = index.load()
    before_row = index.query(before_payload, asset_type="stock")["rows"][0]

    store.write_daily_bars(_bars("000001.SZ", ["20260108"]), asset_type="stock", code="000001.SZ")

    after = scan_inventory(tmp_path)
    after_payload = index.load()
    after_row = index.query(after_payload, asset_type="stock")["rows"][0]
    entry = next(item for item in after.entries if item.relative_path == path.relative_to(tmp_path).as_posix())

    assert list((tmp_path / "stock" / "daily").glob("code=*")) == code_dirs_before
    assert after.signature != before.signature
    assert entry.rows == 3 and entry.end_date == "20260108"
    assert entry.size > next(item for item in before.entries if item.relative_path == entry.relative_path).size
    assert after_row["bars"] == 3
    assert after_row["end"] == "20260108"
    assert after_row["bytes"] == entry.size
    assert before_row["bars"] == 2


def test_range_ready_preserves_minmax_semantics_but_exact_date_checks_membership(tmp_path: Path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(
        _bars("000001.SZ", ["20260102", "20260104"]),
        asset_type="stock",
        code="000001.SZ",
    )

    range_result = DataCoverageService(store).stock_coverage(
        start_date="20260102",
        end_date="20260104",
    )
    missing_interior_date = DataCoverageService(store).stock_coverage(trade_date="20260103")
    inventory, _ = _inventory_api()
    entry = next(item for item in inventory(tmp_path).entries if item.kind == "daily")

    assert (entry.start_date, entry.end_date, entry.rows) == ("20260102", "20260104", 2)
    assert range_result.daily_range_ready_count == 1
    assert missing_interior_date.daily_exact_date_ready_count == 0


def test_inventory_reports_unreadable_parquet_without_inventing_range(tmp_path: Path) -> None:
    scan_inventory, _ = _inventory_api()
    path = tmp_path / "stock" / "daily" / "code=000001.SZ" / "data.parquet"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"not a parquet file")

    snapshot = scan_inventory(tmp_path)

    assert len(snapshot.entries) == 1
    assert snapshot.entries[0].relative_path == "stock/daily/code=000001.SZ/data.parquet"
    assert snapshot.entries[0].start_date is None
    assert snapshot.entries[0].end_date is None
    assert snapshot.warnings
    assert "stock/daily/code=000001.SZ/data.parquet" in snapshot.warnings[0]


def test_failed_parquet_replace_keeps_old_file_and_successful_bulk_writes_invalidate(tmp_path: Path, monkeypatch) -> None:
    scan_inventory, _ = _inventory_api()
    store = MarketDataStore(tmp_path)
    path = store.write_daily_bars(
        _bars("000001.SZ", ["20260102"]),
        asset_type="stock",
        code="000001.SZ",
    )
    original_bytes = path.read_bytes()
    original_writer = pd.DataFrame.to_parquet

    def partial_writer(frame: pd.DataFrame, target, *args, **kwargs):
        Path(target).write_bytes(b"partial parquet")
        raise OSError("simulated serialization failure")

    monkeypatch.setattr(pd.DataFrame, "to_parquet", partial_writer)
    with pytest.raises(OSError, match="simulated serialization failure"):
        store.write_daily_bars(
            _bars("000001.SZ", ["20260105"]),
            asset_type="stock",
            code="000001.SZ",
            overwrite=True,
        )
    monkeypatch.setattr(pd.DataFrame, "to_parquet", original_writer)

    assert path.read_bytes() == original_bytes
    assert not list(path.parent.glob(".*.tmp"))

    def fail_second_asset(frame: pd.DataFrame, target, *args, **kwargs):
        if frame["ts_code"].iloc[0] == "600000.SH":
            raise OSError("simulated second asset failure")
        return original_writer(frame, target, *args, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "to_parquet", fail_second_asset)
    with pytest.raises(OSError, match="simulated second asset failure"):
        store.bulk_upsert_daily_bars(
            pd.concat(
                [
                    _bars("300750.SZ", ["20260102"]),
                    _bars("600000.SH", ["20260102"]),
                ],
                ignore_index=True,
            )
        )
    monkeypatch.setattr(pd.DataFrame, "to_parquet", original_writer)

    committed = {
        entry.code
        for entry in scan_inventory(tmp_path).entries
        if entry.kind == "daily" and entry.asset_type == "stock"
    }
    assert committed == {"000001.SZ", "300750.SZ"}



def test_coverage_cache_refreshes_when_existing_parquet_path_changes(tmp_path: Path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(_bars("000001.SZ", ["20260102", "20260105"]), asset_type="stock", code="000001.SZ")
    index = CoverageIndex(tmp_path)
    before = index.summary(index.load(), "stock")

    store.write_daily_bars(_bars("000001.SZ", ["20260108"]), asset_type="stock", code="000001.SZ")

    after = index.summary(index.load(), "stock")
    assert before["bars"] == 2
    assert after["bars"] == 3
    assert after["end"] == "20260108"


def test_parquet_write_is_atomic_when_serialization_fails(tmp_path: Path, monkeypatch) -> None:
    store = MarketDataStore(tmp_path)
    path = store.write_daily_bars(_bars("000001.SZ", ["20260102"]), asset_type="stock", code="000001.SZ")
    original_bytes = path.read_bytes()

    def partial_writer(frame: pd.DataFrame, target, *args, **kwargs):
        Path(target).write_bytes(b"partial parquet")
        raise OSError("simulated serialization failure")

    monkeypatch.setattr(pd.DataFrame, "to_parquet", partial_writer)
    with pytest.raises(OSError, match="simulated serialization failure"):
        store.write_daily_bars(
            _bars("000001.SZ", ["20260105"]),
            asset_type="stock",
            code="000001.SZ",
            overwrite=True,
        )

    assert path.read_bytes() == original_bytes
    assert not list(path.parent.glob(".*.tmp"))
