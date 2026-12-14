import json

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from app.core.config import PathSettings, Settings
from app.data.storage.parquet_store import MarketDataStore
from app.main import create_app


def test_data_status_reports_latest_dates_and_presence_for_local_datasets(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(
        pd.DataFrame([
            {"ts_code": "000001.SZ", "trade_date": "20260102", "close": 10.0},
            {"ts_code": "000001.SZ", "trade_date": "20260105", "close": 11.0},
        ]),
        asset_type="stock",
        code="000001.SZ",
    )
    store.write_daily_basic(
        pd.DataFrame([{"ts_code": "000001.SZ", "trade_date": "20260105", "total_mv": 100.0}]),
        code="000001.SZ",
    )

    amv_dir = tmp_path / "series" / "amv"
    amv_dir.mkdir(parents=True)
    np.save(amv_dir / "amv_partial.npy", np.array([1.0, 2.0]))
    (amv_dir / "calendar.json").write_text(json.dumps(["20260102", "20260105"]), encoding="utf-8")

    b1_dir = tmp_path / "screen"
    b1_dir.mkdir()
    b1_path = b1_dir / "b1_daily.parquet"
    pd.DataFrame([{"trade_date": "20260105", "code": "000001.SZ", "score": 1.0}]).to_parquet(b1_path, index=False)
    stat = b1_path.stat()
    (b1_dir / "b1_daily.json").write_text(json.dumps({
        "coverage_end": "20260105",
        "generated_at": "2026-01-06T09:00:00",
        "panel_identity": {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns},
    }), encoding="utf-8")

    financials_path = tmp_path / "stock" / "financials" / "code=000001.SZ" / "data.parquet"
    financials_path.parent.mkdir(parents=True)
    pd.DataFrame([
        {"ann_date": "20260106", "end_date": "20251231", "total_assets": 10.0},
        {"ann_date": "20251030", "end_date": "20250930", "total_assets": 9.0},
    ]).to_parquet(financials_path, index=False)

    test_app = create_app(Settings(paths=PathSettings(data_dir=tmp_path)))
    response = TestClient(test_app).get("/data/status")

    assert response.status_code == 200
    assert response.json()["datasets"] == {
        "daily": {"exists": True, "status": "ready", "latest_date": "20260105", "files": 1},
        "daily_basic": {"exists": True, "status": "ready", "latest_date": "20260105", "files": 1},
        "amv": {"exists": True, "status": "ready", "latest_date": "20260105", "rows": 2},
        "b1_panel": {
            "exists": True,
            "status": "ready",
            "latest_date": "20260105",
            "generated_at": "2026-01-06T09:00:00",
        },
        "financials": {
            "exists": True,
            "status": "ready",
            "latest_date": "20260106",
            "latest_period": "20251231",
            "date_basis": "ann_date",
            "files": 1,
            "error": None,
        },
    }
