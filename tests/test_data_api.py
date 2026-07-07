from __future__ import annotations

import pandas as pd
from fastapi.testclient import TestClient

import app.api.routes.data as data_route
from app.core.config import PathSettings, Settings
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.main import create_app


class FakeDailyBasicProvider:
    def __init__(self, token: str) -> None:
        self.token = token

    def fetch_daily_basic_by_trade_date(self, *, trade_date: str) -> pd.DataFrame:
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
    monkeypatch.setattr(data_route, "TushareProvider", FakeDailyBasicProvider)
    test_app = create_app(Settings(paths=PathSettings(data_dir=tmp_path)))

    response = TestClient(test_app).post(
        "/data/sync/daily-basic-date",
        json={"trade_date": "20260102"},
    )

    assert response.status_code == 200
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
