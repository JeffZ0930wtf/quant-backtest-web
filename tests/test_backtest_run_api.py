from __future__ import annotations

import pandas as pd
from fastapi.testclient import TestClient

from app.core.config import PathSettings, Settings
from app.data.storage.parquet_store import MarketDataStore
from app.main import create_app


def test_strategy_run_api_persists_success_and_exposes_history(tmp_path) -> None:
    data_dir = tmp_path / "data"
    result_dir = tmp_path / "results"
    _write_bars(data_dir)
    test_app = create_app(Settings(paths=PathSettings(data_dir=data_dir, result_dir=result_dir)))
    client = TestClient(test_app)

    response = client.post("/strategy/run", json=_strategy_request("buy-and-hold"))

    assert response.status_code == 200
    payload = response.json()
    backtest_id = payload["backtest_id"]
    assert payload["strategy_name"] == "buy-and-hold"
    assert (result_dir / "backtests" / f"{backtest_id}.json").exists()

    list_response = client.get("/backtests")
    assert list_response.status_code == 200
    summaries = list_response.json()
    assert summaries[0]["backtest_id"] == backtest_id
    assert summaries[0]["strategy_name"] == "buy-and-hold"
    assert summaries[0]["status"] == "success"
    assert summaries[0]["total_return"] is not None

    detail_response = client.get(f"/backtests/{backtest_id}")
    assert detail_response.status_code == 200
    detail = detail_response.json()
    assert detail["backtest_id"] == backtest_id
    assert detail["status"] == "success"
    assert detail["result"]["strategy_name"] == "buy-and-hold"


def test_strategy_run_api_normalizes_stock_code_and_syncs_missing_data(tmp_path, monkeypatch) -> None:
    import app.api.routes.strategy as strategy_route

    monkeypatch.setattr(strategy_route, "create_data_provider", lambda settings: FakeProvider())
    data_dir = tmp_path / "data"
    result_dir = tmp_path / "results"
    test_app = create_app(Settings(paths=PathSettings(data_dir=data_dir, result_dir=result_dir)))
    client = TestClient(test_app)

    response = client.post("/strategy/run", json=_strategy_request("buy-and-hold", code="000001"))

    assert response.status_code == 200
    payload = response.json()
    assert payload["scope"]["assets"] == [{"asset_type": "stock", "code": "000001.SZ"}]
    assert payload["payload"]["data_preparation"]["stock:000001.SZ"]["synced"] is True
    assert (data_dir / "stock" / "daily" / "code=000001.SZ" / "data.parquet").exists()


def test_strategy_run_api_persists_data_preparation_failure(tmp_path, monkeypatch) -> None:
    import app.api.routes.strategy as strategy_route

    monkeypatch.setattr(strategy_route, "create_data_provider", lambda settings: FailingProvider())
    test_app = create_app(Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results")))
    client = TestClient(test_app)

    response = client.post("/strategy/run", json=_strategy_request("buy-and-hold", code="000001"))

    assert response.status_code == 400
    payload = response.json()
    assert payload["detail"] == "Data preparation failed for stock:000001.SZ: Tushare token is not configured"
    detail = client.get(f"/backtests/{payload['backtest_id']}").json()
    assert detail["status"] == "failed"
    assert detail["error"]["message"] == payload["detail"]


def test_strategy_run_api_persists_business_failure_with_backtest_id(tmp_path) -> None:
    test_app = create_app(Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results")))
    client = TestClient(test_app)

    response = client.post("/strategy/run", json=_strategy_request("missing-strategy"))

    assert response.status_code == 400
    payload = response.json()
    assert payload["detail"] == "Unknown strategy: missing-strategy"
    backtest_id = payload["backtest_id"]

    detail = client.get(f"/backtests/{backtest_id}").json()
    assert detail["status"] == "failed"
    assert detail["error"]["type"] == "ValueError"
    assert detail["error"]["message"] == "Unknown strategy: missing-strategy"
    assert "Unknown strategy: missing-strategy" in detail["error"]["traceback"]


def test_strategy_run_api_persists_unexpected_failure_with_traceback(tmp_path, monkeypatch) -> None:
    import app.api.routes.strategy as strategy_route

    def raise_unexpected(*args, **kwargs):
        raise RuntimeError("strategy exploded")

    data_dir = tmp_path / "data"
    _write_bars(data_dir)
    monkeypatch.setattr(strategy_route, "run_strategy", raise_unexpected)
    test_app = create_app(Settings(paths=PathSettings(data_dir=data_dir, result_dir=tmp_path / "results")))
    client = TestClient(test_app)

    response = client.post("/strategy/run", json=_strategy_request("buy-and-hold"))

    assert response.status_code == 500
    payload = response.json()
    assert payload["detail"] == "strategy exploded"
    detail = client.get(f"/backtests/{payload['backtest_id']}").json()
    assert detail["status"] == "failed"
    assert detail["error"]["type"] == "RuntimeError"
    assert "RuntimeError: strategy exploded" in detail["error"]["traceback"]


def test_backtest_detail_returns_404_for_missing_id(tmp_path) -> None:
    test_app = create_app(Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results")))

    response = TestClient(test_app).get("/backtests/missing-id")

    assert response.status_code == 404
    assert response.json() == {"detail": "Backtest run not found: missing-id"}


def _strategy_request(strategy_name: str, *, code: str = "000001.SZ") -> dict:
    return {
        "strategy_name": strategy_name,
        "scope": {
            "assets": [{"asset_type": "stock", "code": code}],
            "start_date": "20260101",
            "end_date": "20260131",
            "frequency": "daily",
            "adjust": "none",
        },
    }


def _write_bars(data_dir) -> None:
    MarketDataStore(data_dir).write_daily_bars(
        pd.DataFrame(
            [
                {"ts_code": "000001.SZ", "trade_date": "20260101", "open": 10.5, "close": 10.5},
                {"ts_code": "000001.SZ", "trade_date": "20260131", "open": 10.2, "close": 10.2},
            ]
        ),
        asset_type="stock",
        code="000001.SZ",
    )


class FakeProvider:
    def fetch_stock_daily(
        self,
        *,
        ts_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        return pd.DataFrame(
            [
                _bar(ts_code, "20260101", 10.0),
                _bar(ts_code, "20260131", 12.0),
            ]
        )

    def fetch_index_daily(self, *, index_code: str, start_date: str | None = None, end_date: str | None = None):
        raise AssertionError("index sync should not be used")

    def fetch_sector_daily(self, *, sector_code: str, start_date: str | None = None, end_date: str | None = None):
        raise AssertionError("sector sync should not be used")


class FailingProvider(FakeProvider):
    def fetch_stock_daily(
        self,
        *,
        ts_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        raise ValueError("Tushare token is not configured")


def _bar(code: str, trade_date: str, close: float) -> dict[str, object]:
    return {
        "ts_code": code,
        "trade_date": trade_date,
        "open": close,
        "high": close,
        "low": close,
        "close": close,
        "volume": 10000.0,
        "amount": 100000.0,
    }
