from __future__ import annotations

import pandas as pd
from fastapi.testclient import TestClient

from app.core.config import PathSettings, Settings
from app.data.storage.parquet_store import MarketDataStore
from app.main import create_app


def test_portfolio_backtest_run_persists_success(tmp_path) -> None:
    _write_bars(tmp_path / "data")
    client = _client(tmp_path)

    response = client.post("/portfolio-backtest/run", json=_request())

    assert response.status_code == 200
    payload = response.json()
    backtest_id = payload["backtest_id"]
    assert payload["strategy_name"] == "portfolio-screener"
    assert payload["positions"]
    assert payload["daily_selections"]
    assert payload["metrics"]["total_return"] is not None

    detail = client.get(f"/backtests/{backtest_id}").json()
    assert detail["status"] == "success"
    assert detail["result"]["strategy_name"] == "portfolio-screener"
    assert detail["result"]["positions"]


def test_portfolio_backtest_run_persists_unsupported_all_a_failure(tmp_path) -> None:
    client = _client(tmp_path)

    response = client.post(
        "/portfolio-backtest/run",
        json={
            **_request(),
            "universe": {"type": "all_a"},
        },
    )

    assert response.status_code == 400
    payload = response.json()
    assert payload["detail"] == "Universe type all_a is not supported in phase D"
    detail = client.get(f"/backtests/{payload['backtest_id']}").json()
    assert detail["status"] == "failed"
    assert detail["error"]["message"] == payload["detail"]


def test_portfolio_backtest_run_persists_invalid_rule_failure(tmp_path) -> None:
    _write_bars(tmp_path / "data")
    client = _client(tmp_path)

    response = client.post(
        "/portfolio-backtest/run",
        json={
            **_request(),
            "screening_rules": [{"field": "ma5", "operator": ">", "value": 10}],
        },
    )

    assert response.status_code == 400
    payload = response.json()
    assert payload["detail"] == "Screener field not found: ma5"
    detail = client.get(f"/backtests/{payload['backtest_id']}").json()
    assert detail["status"] == "failed"


def _client(tmp_path) -> TestClient:
    return TestClient(
        create_app(
            Settings(
                paths=PathSettings(
                    data_dir=tmp_path / "data",
                    result_dir=tmp_path / "results",
                )
            )
        )
    )


def _request() -> dict[str, object]:
    return {
        "strategy_name": "portfolio-screener",
        "scope": {
            "assets": [
                {"asset_type": "stock", "code": "000001.SZ"},
                {"asset_type": "stock", "code": "600000.SH"},
            ],
            "start_date": "20260102",
            "end_date": "20260103",
            "frequency": "daily",
            "adjust": "none",
        },
        "universe": {"type": "manual", "codes": ["000001", "600000"]},
        "indicators": [],
        "screening_rules": [{"field": "close", "operator": ">", "value": 0}],
        "ranking_rules": [{"field": "amount", "direction": "desc"}],
        "position_limits": {"max_positions": 1, "max_weight_per_asset": 0.5, "cash_reserve": 0.1},
    }


def _write_bars(data_dir) -> None:
    store = MarketDataStore(data_dir)
    store.write_daily_bars(
        pd.DataFrame(
            [
                _bar("000001.SZ", "20260101", 10.0, 10.0, 100.0),
                _bar("000001.SZ", "20260102", 10.0, 10.0, 300.0),
                _bar("000001.SZ", "20260103", 10.0, 10.0, 300.0),
            ]
        ),
        asset_type="stock",
        code="000001.SZ",
    )
    store.write_daily_bars(
        pd.DataFrame(
            [
                _bar("600000.SH", "20260101", 20.0, 20.0, 200.0),
                _bar("600000.SH", "20260102", 20.0, 20.0, 100.0),
                _bar("600000.SH", "20260103", 22.0, 22.0, 100.0),
            ]
        ),
        asset_type="stock",
        code="600000.SH",
    )


def _bar(ts_code: str, trade_date: str, open_price: float, close_price: float, amount: float) -> dict[str, object]:
    return {
        "ts_code": ts_code,
        "trade_date": trade_date,
        "open": open_price,
        "high": max(open_price, close_price),
        "low": min(open_price, close_price),
        "close": close_price,
        "vol": amount * 10,
        "amount": amount,
    }
