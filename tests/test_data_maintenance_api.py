from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes.data_maintenance import router
from app.core.config import PathSettings, Settings
from app.data.storage.parquet_store import MarketDataStore
from app.tasks.service import TaskService


class SentinelProvider:
    def __init__(self) -> None:
        self.calls = 0

    def query(self, api_name: str, **params: object) -> pd.DataFrame:
        self.calls += 1
        raise ValueError("token=sentinel-api-secret")


def _client(tmp_path: Path):
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    app = FastAPI()
    app.state.settings = settings
    app.state.task_service = TaskService(settings.paths.result_dir)
    app.state.data_store = MarketDataStore(settings.paths.data_dir)
    app.state.data_provider = SentinelProvider()
    app.include_router(router)
    return TestClient(app), app


def test_maintenance_api_returns_202_and_safe_terminal_result(tmp_path: Path) -> None:
    client, app = _client(tmp_path)
    store: MarketDataStore = app.state.data_store
    universe = store.base_dir / "universe" / "stock_basic.parquet"
    universe.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([{"ts_code": "000001.SZ"}]).to_parquet(universe, index=False)

    response = client.post(
        "/data/maintenance/jobs",
        json={
            "kind": "full_history",
            "workflow": "stock_history",
            "options": {"codes": ["000001.SZ"], "workers": 1, "rate": 0},
            "scope": None,
        },
    )

    assert response.status_code == 202
    queued = response.json()
    assert queued["status"] == "queued"
    result_response = client.get(f"/data/maintenance/runs/{queued['maintenance_id']}")
    assert result_response.status_code == 200
    result = result_response.json()
    assert result["status"] == "failed"
    assert result["errors"][0]["item"] == "000001.SZ"
    assert "legacy_payload" not in result
    assert "sentinel-api-secret" not in json.dumps(result)
    assert app.state.data_provider.calls == 1


def test_maintenance_api_unknown_run_is_404(tmp_path: Path) -> None:
    client, _app = _client(tmp_path)

    response = client.get("/data/maintenance/runs/unknown-operation")

    assert response.status_code == 404
