from __future__ import annotations

import pandas as pd
from fastapi.testclient import TestClient

import app.api.routes.data as data_route
from app.core.config import PathSettings, Settings
from app.data.sync.runs import SyncRunRecord, SyncRunStatus, SyncRunStore
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.main import create_app


class FakeDailyBasicProvider:
    def __init__(self, token: str) -> None:
        self.token = token
        self.calls: list[str] = []

    def fetch_daily_basic_by_trade_date(self, *, trade_date: str) -> pd.DataFrame:
        self.calls.append(trade_date)
        return pd.DataFrame(
            [
                {
                    "ts_code": "000001.SZ",
                    "trade_date": trade_date,
                    "total_mv": 1.5,
                    "circ_mv": 1.0,
                }
            ]
        )


def test_sync_daily_basic_date_endpoint_writes_local_data(tmp_path, monkeypatch) -> None:
    provider_instances: list[FakeDailyBasicProvider] = []

    def make_provider(token: str) -> FakeDailyBasicProvider:
        provider = FakeDailyBasicProvider(token)
        provider_instances.append(provider)
        return provider

    monkeypatch.setattr(data_route, "TushareProvider", make_provider)
    test_app = create_app(
        Settings(paths=PathSettings(data_dir=tmp_path, result_dir=tmp_path / "results"))
    )

    response = TestClient(test_app).post(
        "/data/sync/daily-basic-date",
        json={"trade_date": "20260102"},
    )

    assert response.status_code == 200
    assert provider_instances[0].calls == ["20260102"]
    assert response.json() == {
        "dataset": "stock.daily_basic.20260102",
        "rows": 1,
        "path": (tmp_path / "stock" / "daily_basic").as_posix(),
    }
    assert DuckDBMarketData(MarketDataStore(tmp_path)).daily_basic(code="000001.SZ").to_dict("records") == [
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260102",
            "total_mv": 15000.0,
            "circ_mv": 10000.0,
        }
    ]


def test_data_sync_runs_returns_recent_records(tmp_path) -> None:
    test_app = create_app(Settings(paths=PathSettings(data_dir=tmp_path)))
    SyncRunStore(tmp_path).save(
        SyncRunRecord(
            sync_id="sync-1",
            dataset="stock.daily",
            status=SyncRunStatus.SUCCESS,
            created_at="2026-07-13T01:00:00+00:00",
            requested_count=1,
            row_count=2,
            success_count=1,
        )
    )

    response = TestClient(test_app).get("/data/sync-runs")

    assert response.status_code == 200
    payload = response.json()
    assert payload[0]["sync_id"] == "sync-1"
    assert payload[0]["dataset"] == "stock.daily"


def test_data_status_includes_health_fields(tmp_path) -> None:
    test_app = create_app(Settings(paths=PathSettings(data_dir=tmp_path)))
    store = MarketDataStore(tmp_path)
    store.write_stock_basic(pd.DataFrame([{"ts_code": "000001.SZ"}]))

    response = TestClient(test_app).get("/data/status?trade_date=20260102")

    assert response.status_code == 200
    payload = response.json()
    assert "daily_ready_ratio" in payload
    assert "daily_basic_ready_ratio" in payload
    assert "daily_health" in payload
    assert "daily_basic_health" in payload

def test_sync_daily_basic_date_endpoint_hides_provider_failure(tmp_path, monkeypatch) -> None:
    class FailingProvider:
        def __init__(self, token: str) -> None:
            self.token = token

        def fetch_daily_basic_by_trade_date(self, *, trade_date: str) -> pd.DataFrame:
            raise ValueError("token=sentinel-old-api-secret")

    monkeypatch.setattr(data_route, "TushareProvider", FailingProvider)
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    test_app = create_app(settings)

    response = TestClient(test_app).post(
        "/data/sync/daily-basic-date",
        json={"trade_date": "20260102"},
    )

    assert response.status_code == 400
    assert "sentinel-old-api-secret" not in response.text
    result_files = list((settings.paths.result_dir / "data_updates").glob("*.json"))
    assert len(result_files) == 1
    assert "sentinel-old-api-secret" not in result_files[0].read_text(encoding="utf-8")
    assert not (settings.paths.data_dir / "stock" / "daily_basic").exists()
