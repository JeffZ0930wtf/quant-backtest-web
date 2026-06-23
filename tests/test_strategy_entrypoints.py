from __future__ import annotations

import json

import pandas as pd
from click.testing import CliRunner
from fastapi.testclient import TestClient

from app.cli import cli
from app.core.config import PathSettings, Settings, get_settings
from app.data.storage.parquet_store import MarketDataStore
from app.main import create_app


def test_strategy_run_cli_runs_buy_and_hold(tmp_path, monkeypatch) -> None:
    _write_bars(tmp_path)
    monkeypatch.setenv("QUANT_DATA_DIR", tmp_path.as_posix())
    get_settings.cache_clear()

    result = CliRunner().invoke(
        cli,
        [
            "strategy",
            "run",
            "buy-and-hold",
            "--asset",
            "stock:000001.SZ",
            "--start-date",
            "20260101",
            "--end-date",
            "20260131",
        ],
    )

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload == {
        "strategy_name": "buy-and-hold",
        "scope": {
            "assets": [{"asset_type": "stock", "code": "000001.SZ"}],
            "start_date": "20260101",
            "end_date": "20260131",
            "frequency": "daily",
            "adjust": "none",
        },
        "payload": {
            "asset_count": 1,
            "first_close": 10.5,
            "last_close": 10.2,
        },
    }


def test_strategy_run_api_runs_buy_and_hold(tmp_path) -> None:
    _write_bars(tmp_path)
    test_app = create_app(Settings(paths=PathSettings(data_dir=tmp_path)))

    response = TestClient(test_app).post(
        "/strategy/run",
        json={
            "strategy_name": "buy-and-hold",
            "scope": {
                "assets": [{"asset_type": "stock", "code": "000001.SZ"}],
                "start_date": "20260101",
                "end_date": "20260131",
                "frequency": "daily",
                "adjust": "none",
            },
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "strategy_name": "buy-and-hold",
        "scope": {
            "assets": [{"asset_type": "stock", "code": "000001.SZ"}],
            "start_date": "20260101",
            "end_date": "20260131",
            "frequency": "daily",
            "adjust": "none",
        },
        "payload": {
            "asset_count": 1,
            "first_close": 10.5,
            "last_close": 10.2,
        },
    }


def _write_bars(data_dir) -> None:
    MarketDataStore(data_dir).write_daily_bars(
        pd.DataFrame(
            [
                {"ts_code": "000001.SZ", "trade_date": "20260102", "close": 10.5},
                {"ts_code": "000001.SZ", "trade_date": "20260105", "close": 10.2},
            ]
        ),
        asset_type="stock",
        code="000001.SZ",
    )
