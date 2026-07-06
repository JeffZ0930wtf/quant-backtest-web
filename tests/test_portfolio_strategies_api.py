from __future__ import annotations

import pandas as pd
from fastapi.testclient import TestClient

from app.core.config import PathSettings, Settings
from app.data.storage.parquet_store import MarketDataStore
from app.main import create_app


def test_list_portfolio_strategies_returns_public_metadata(tmp_path) -> None:
    response = _client(tmp_path).get("/portfolio-strategies")

    assert response.status_code == 200
    assert response.json() == [
        {
            "name": "ma-volume-breakout",
            "display_name": "均线放量突破",
            "description": "示例组合策略：均线过滤、成交额排序、固定仓位约束。",
            "frequency": "daily",
            "adjust": "none",
            "status": "example",
        }
    ]


def test_run_portfolio_strategy_persists_result_with_snapshot_and_contributions(tmp_path) -> None:
    _write_bars(tmp_path / "data", start_date="20251103")
    client = _client(tmp_path)

    response = client.post(
        "/portfolio-strategies/run",
        json={"strategy_name": "ma-volume-breakout", "start_date": "20260102", "end_date": "20260103"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["strategy_name"] == "ma-volume-breakout"
    assert payload["scope"]["start_date"] == "20260102"
    assert payload["payload"]["data_start_date"] == "20251103"
    assert payload["payload"]["strategy_definition"]["warmup_days"] == 60
    assert payload["payload"]["strategy_definition"]["factor_requests"] == [
        {"id": "ma", "kind": "indicator", "params": {"windows": [2]}, "alias": None}
    ]
    assert payload["daily_selections"][0]["selection_date"] == "20260101"
    assert payload["daily_selections"][0]["execution_date"] == "20260102"
    assert payload["asset_contributions"]
    assert payload["best_asset"]["asset"]["code"]
    assert payload["worst_asset"]["asset"]["code"]

    detail = client.get(f"/backtests/{payload['backtest_id']}").json()
    assert detail["status"] == "success"
    assert detail["result"]["asset_contributions"] == payload["asset_contributions"]


def test_unknown_portfolio_strategy_does_not_create_backtest_record(tmp_path) -> None:
    client = _client(tmp_path)

    response = client.post(
        "/portfolio-strategies/run",
        json={"strategy_name": "missing", "start_date": "20260102", "end_date": "20260103"},
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "Unknown portfolio strategy: missing"}
    assert client.get("/backtests").json() == []


def test_portfolio_strategy_data_preparation_failure_is_persisted(tmp_path) -> None:
    client = _client(tmp_path)

    response = client.post(
        "/portfolio-strategies/run",
        json={"strategy_name": "ma-volume-breakout", "start_date": "20260102", "end_date": "20260103"},
    )

    assert response.status_code == 400
    payload = response.json()
    assert "backtest_id" in payload
    assert "Market data preparation failed" in payload["detail"]
    detail = client.get(f"/backtests/{payload['backtest_id']}").json()
    assert detail["status"] == "failed"
    assert detail["error"]["message"] == payload["detail"]


def test_legacy_portfolio_backtest_endpoint_still_works(tmp_path) -> None:
    _write_bars(tmp_path / "data", start_date="20260101")
    client = _client(tmp_path)

    response = client.post("/portfolio-backtest/run", json=_legacy_request())

    assert response.status_code == 200
    assert response.json()["strategy_name"] == "portfolio-screener"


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


def _legacy_request() -> dict[str, object]:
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
        "universe": {"type": "manual", "codes": ["000001.SZ", "600000.SH"]},
        "indicators": [],
        "screening_rules": [{"field": "close", "operator": ">", "value": 0}],
        "ranking_rules": [{"field": "amount", "direction": "desc"}],
        "position_limits": {"max_positions": 1, "max_weight_per_asset": 0.5, "cash_reserve": 0.1},
    }


def _write_bars(data_dir, *, start_date: str) -> None:
    store = MarketDataStore(data_dir)
    for code, rows in {
        "000001.SZ": [
            (start_date, 8.0, 8.0, 100.0),
            ("20260101", 9.0, 9.0, 120.0),
            ("20260102", 10.0, 11.0, 300.0),
            ("20260103", 12.0, 12.0, 300.0),
        ],
        "600000.SH": [
            (start_date, 20.0, 20.0, 100.0),
            ("20260101", 20.0, 20.0, 200.0),
            ("20260102", 20.0, 20.0, 100.0),
            ("20260103", 22.0, 22.0, 100.0),
        ],
        "601799.SH": [
            (start_date, 30.0, 30.0, 100.0),
            ("20260101", 30.0, 30.0, 150.0),
            ("20260102", 30.0, 30.0, 80.0),
            ("20260103", 29.0, 29.0, 80.0),
        ],
    }.items():
        store.write_daily_bars(
            pd.DataFrame(
                [
                    {
                        "ts_code": code,
                        "trade_date": trade_date,
                        "open": open_price,
                        "high": max(open_price, close_price),
                        "low": min(open_price, close_price),
                        "close": close_price,
                        "vol": amount * 10,
                        "amount": amount,
                    }
                    for trade_date, open_price, close_price, amount in rows
                ]
            ),
            asset_type="stock",
            code=code,
        )
