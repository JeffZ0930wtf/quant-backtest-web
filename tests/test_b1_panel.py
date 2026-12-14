from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from app.data.storage.parquet_store import MarketDataStore
from app.market.scope import AssetType
from app.screener.b1_panel import (
    PANEL_VERSION,
    b1_panel_is_current,
    build_b1_panel,
    meta_path,
    panel_path,
    read_b1_panel_cache,
)


def _bars(dates: list[str]) -> pd.DataFrame:
    close = [10.0 + index * 0.01 for index in range(len(dates))]
    return pd.DataFrame(
        {
            "trade_date": dates,
            "open": close,
            "high": [value * 1.005 for value in close],
            "low": [value * 0.995 for value in close],
            "close": close,
            "volume": [1000.0] * len(dates),
            "adj_factor": [1.0] * len(dates),
        }
    )


def _store(data_dir: Path, code: str, dates: list[str]) -> MarketDataStore:
    store = MarketDataStore(data_dir)
    store.write_daily_bars(_bars(dates), asset_type=AssetType.STOCK, code=code)
    return store


def test_panel_coverage_tracks_latest_input_even_when_latest_day_has_no_signal(tmp_path: Path) -> None:
    dates = pd.bdate_range("2025-01-01", periods=90).strftime("%Y%m%d").tolist()
    _store(tmp_path, "000001.SZ", dates)

    panel = build_b1_panel(tmp_path)

    metadata = json.loads(meta_path(tmp_path).read_text(encoding="utf-8"))
    assert panel.empty
    assert metadata["version"] == PANEL_VERSION
    assert metadata["coverage_start"] == dates[0]
    assert metadata["coverage_end"] == dates[-1]
    assert metadata["last_date"] == ""
    assert metadata["code_inputs"]["000001.SZ"]["coverage_end"] == dates[-1]
    assert b1_panel_is_current(tmp_path)
    cached = read_b1_panel_cache(tmp_path)
    assert cached is not None and cached[0].empty


def test_cache_misses_on_legacy_metadata_adjustment_or_parameter_mismatch(tmp_path: Path) -> None:
    dates = pd.bdate_range("2025-01-01", periods=75).strftime("%Y%m%d").tolist()
    store = _store(tmp_path, "000001.SZ", dates)
    build_b1_panel(tmp_path)

    assert read_b1_panel_cache(tmp_path) is not None
    assert read_b1_panel_cache(tmp_path, adjust="none") is None
    assert read_b1_panel_cache(tmp_path, params={"window": 20, "ratio": 1.0, "min_days": 3, "j_max": 13.0, "pct_min": -2.0, "pct_max": 2.0}) is None

    metadata = json.loads(meta_path(tmp_path).read_text(encoding="utf-8"))
    metadata["version"] = 3
    metadata["params"]["ratio"] = 1.0
    meta_path(tmp_path).write_text(json.dumps(metadata), encoding="utf-8")
    assert read_b1_panel_cache(tmp_path) is None

    store.write_daily_bars(_bars(["20250418"]), asset_type=AssetType.STOCK, code="000001.SZ")
    assert not b1_panel_is_current(tmp_path)


def test_historical_build_marks_a_later_listed_stock_as_zero_coverage(tmp_path: Path) -> None:
    earlier = pd.bdate_range("2025-01-01", periods=40).strftime("%Y%m%d").tolist()
    later = pd.bdate_range("2026-01-01", periods=40).strftime("%Y%m%d").tolist()
    _store(tmp_path, "000001.SZ", earlier)
    _store(tmp_path, "000002.SZ", later)

    panel = build_b1_panel(tmp_path, end=earlier[-1])

    metadata = json.loads(meta_path(tmp_path).read_text(encoding="utf-8"))
    assert panel.empty
    assert metadata["coverage_end"] == earlier[-1]
    assert metadata["code_inputs"]["000002.SZ"]["coverage_start"] == ""
    assert metadata["code_inputs"]["000002.SZ"]["coverage_end"] == ""
    assert read_b1_panel_cache(tmp_path) is not None


def test_failed_or_cancelled_rebuild_keeps_the_previous_panel_pair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dates = pd.bdate_range("2025-01-01", periods=80).strftime("%Y%m%d").tolist()
    store = _store(tmp_path, "000001.SZ", dates)
    build_b1_panel(tmp_path)
    previous_panel = panel_path(tmp_path).read_bytes()
    previous_sidecar = meta_path(tmp_path).read_bytes()

    progress_calls = 0

    def cancel(done: int, total: int) -> None:
        nonlocal progress_calls
        progress_calls += 1
        if progress_calls > 1 and done == total:
            raise RuntimeError("cancelled before publish")

    with pytest.raises(RuntimeError, match="cancelled"):
        build_b1_panel(tmp_path, progress=cancel)
    assert panel_path(tmp_path).read_bytes() == previous_panel
    assert meta_path(tmp_path).read_bytes() == previous_sidecar

    store.write_daily_bars(_bars(["20250423"]), asset_type=AssetType.STOCK, code="000001.SZ")
    def fail_write(self: pd.DataFrame, *args, **kwargs) -> None:
        raise OSError("write failed")

    monkeypatch.setattr(pd.DataFrame, "to_parquet", fail_write)
    with pytest.raises(OSError, match="write failed"):
        build_b1_panel(tmp_path)
    monkeypatch.undo()
    assert panel_path(tmp_path).read_bytes() == previous_panel
    assert meta_path(tmp_path).read_bytes() == previous_sidecar

