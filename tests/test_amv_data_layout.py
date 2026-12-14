from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
from app.core.config import PathSettings, Settings
from app.core.paths import amv_reference_data_dir, amv_series_dir
from app.main import create_app
from fastapi.testclient import TestClient


def test_amv_data_directories_use_the_configured_data_root_and_explicit_legacy_override(
    tmp_path: Path, monkeypatch
) -> None:
    data_dir = tmp_path / "configured-data"
    legacy_root = tmp_path / "old-amv-bt"
    monkeypatch.setenv("QBW_AMV_BT_DIR", str(legacy_root))

    assert amv_series_dir(data_dir) == data_dir / "series" / "amv"
    assert amv_reference_data_dir(data_dir) == legacy_root / "data"

    monkeypatch.delenv("QBW_AMV_BT_DIR")
    assert amv_reference_data_dir(data_dir) == data_dir / "reference" / "amv"


def test_amv_api_reads_the_app_data_root_without_changing_response_shape(tmp_path: Path, monkeypatch) -> None:
    data_dir = tmp_path / "configured-data"
    series_dir = amv_series_dir(data_dir)
    series_dir.mkdir(parents=True)
    np.save(series_dir / "amv_partial.npy", np.asarray([100.0, 110.0]))
    (series_dir / "calendar.json").write_text(
        json.dumps(["2026-12-01", "2026-12-02"]), encoding="utf-8"
    )
    legacy_data_dir = tmp_path / "legacy-amv" / "data"
    legacy_data_dir.mkdir(parents=True)
    np.save(legacy_data_dir / "amv_partial.npy", np.asarray([999.0]))
    (legacy_data_dir / "calendar.json").write_text('["2026-12-03"]', encoding="utf-8")
    monkeypatch.setenv("QBW_AMV_BT_DIR", str(legacy_data_dir.parent))

    client = TestClient(create_app(Settings(paths=PathSettings(data_dir=data_dir))))
    response = client.get("/amv/series")

    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 2
    assert body["points"][-1]["trade_date"] == "20261202"
    assert body["points"][-1]["value"] == 110.0
    assert set(body["points"][-1]) == {"trade_date", "value", "ma", "pct"}


def test_amv_api_cache_distinguishes_roots_with_matching_file_mtimes(tmp_path: Path) -> None:
    timestamp_ns = 1_800_000_000_000_000_000
    responses = []
    for name, value in (("first", 100.0), ("second", 200.0)):
        data_dir = tmp_path / name
        series_dir = amv_series_dir(data_dir)
        series_dir.mkdir(parents=True)
        values_path = series_dir / "amv_partial.npy"
        calendar_path = series_dir / "calendar.json"
        np.save(values_path, np.asarray([value]))
        calendar_path.write_text('["2026-12-01"]', encoding="utf-8")
        os.utime(values_path, ns=(timestamp_ns, timestamp_ns))
        os.utime(calendar_path, ns=(timestamp_ns, timestamp_ns))

        client = TestClient(create_app(Settings(paths=PathSettings(data_dir=data_dir))))
        responses.append(client.get("/amv/series").json())

    assert responses[0]["points"][0]["value"] == 100.0
    assert responses[1]["points"][0]["value"] == 200.0


def test_amv_api_cache_refreshes_when_only_the_pair_calendar_changes(tmp_path: Path) -> None:
    data_dir = tmp_path / "configured-data"
    series_dir = amv_series_dir(data_dir)
    series_dir.mkdir(parents=True)
    values_path = series_dir / "amv_partial.npy"
    calendar_path = series_dir / "calendar.json"
    np.save(values_path, np.asarray([100.0]))
    calendar_path.write_text('["2026-12-01"]', encoding="utf-8")
    values_mtime_ns = values_path.stat().st_mtime_ns
    calendar_mtime_ns = calendar_path.stat().st_mtime_ns
    client = TestClient(create_app(Settings(paths=PathSettings(data_dir=data_dir))))

    first = client.get("/amv/series").json()
    calendar_path.write_text('["2026-12-02"]', encoding="utf-8")
    os.utime(values_path, ns=(values_mtime_ns, values_mtime_ns))
    os.utime(calendar_path, ns=(calendar_mtime_ns + 1_000_000_000, calendar_mtime_ns + 1_000_000_000))

    second = client.get("/amv/series").json()

    assert first["points"][0]["trade_date"] == "20261201"
    assert second["points"][0]["trade_date"] == "20261202"
