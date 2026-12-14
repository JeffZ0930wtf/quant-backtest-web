from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.core.config import PathSettings, Settings
from app.data.storage.parquet_store import MarketDataStore
from app.main import create_app


@pytest.mark.parametrize("end_date,expected_end", [(None, "20261208"), ("20261130", "20261130")])
def test_amv_uses_updated_warehouse_prices_with_an_optional_end_date(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, end_date: str | None, expected_end: str
) -> None:
    dates = ["20261127", "20261130", "20261201", "20261208"]
    reference = tmp_path / "amv_bt" / "data"
    reference.mkdir(parents=True)
    monkeypatch.setenv("QBW_AMV_BT_DIR", str(reference.parent))
    store = MarketDataStore(tmp_path / "warehouse")
    active_amv = store.base_dir / "series" / "amv"
    active_amv.mkdir(parents=True)
    (active_amv / "calendar.json").write_text(json.dumps(dates), encoding="utf-8")
    np.save(active_amv / "amv_partial.npy", [100.0, 105.0, 106.0, 107.0])
    frame = pd.DataFrame({
        "trade_date": dates, "open": [10.0, 11.0, 12.0, 13.0],
        "high": [10.0, 11.0, 12.0, 13.0], "low": [10.0, 11.0, 12.0, 13.0],
        "close": [10.0, 11.0, 12.0, 13.0], "volume": [1000.0] * 4,
        "adj_factor": [1.0] * 4,
    })
    for code, filename in (("932000.CSI", "idx2000.csv"), ("000905.SH", "idx500.csv"), ("000300.SH", "idx300.csv")):
        store.write_daily_bars(frame, asset_type="index", code=code)
        stale = frame.iloc[:2].rename(columns={"trade_date": "date"}).copy()
        stale[["open", "high", "low", "close"]] = 999.0
        stale.to_csv(reference / filename, index=False)
    settings = Settings(paths=PathSettings(data_dir=store.base_dir, result_dir=tmp_path / "results"))
    request = {"strategy": {"name": "0AMV_multidx"}, "start_date": dates[0]}
    if end_date is not None:
        request["end_date"] = end_date
    with TestClient(create_app(settings)) as client:
        response = client.post("/backtest/run", json=request)
    assert response.status_code == 200, response.text
    result = response.json()
    actual_end = result["equity_curve"][-1]["trade_date"].replace("-", "")
    assert actual_end == expected_end
    assert len(result["trades"]) == 3
    assert {trade["price"] for trade in result["trades"]} == {11.0}
