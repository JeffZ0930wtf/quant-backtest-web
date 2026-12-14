from __future__ import annotations

import json

import pandas as pd
import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient

from app.cli import cli
from app.core.config import PathSettings, Settings, get_settings
from app.data.storage.parquet_store import MarketDataStore
from app.main import create_app


def test_strategy_run_cli_runs_buy_and_hold(tmp_path, monkeypatch) -> None:
    _write_bars(tmp_path)
    config_path = tmp_path / "settings.toml"
    config_path.write_text(
        f"""
[paths]
data_dir = "{tmp_path.as_posix()}"
result_dir = "{(tmp_path / "results").as_posix()}"
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("QUANT_CONFIG_PATH", config_path.as_posix())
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
    assert "backtest_id" in payload
    assert payload["strategy_name"] == "buy-and-hold"
    assert payload["scope"] == {
        "assets": [{"asset_type": "stock", "code": "000001.SZ"}],
        "start_date": "20260101",
        "end_date": "20260131",
        "frequency": "daily",
        "adjust": "none",
    }
    _assert_buy_and_hold_backtest_result(payload)


def test_strategy_run_api_runs_buy_and_hold(tmp_path) -> None:
    _write_bars(tmp_path)
    test_app = create_app(Settings(paths=PathSettings(data_dir=tmp_path, result_dir=tmp_path / "results")))
    start_date = "20260102"
    end_date = "20260105"

    response = TestClient(test_app).post(
        "/strategy/run",
        json={
                "strategy_name": "buy-and-hold",
                "scope": {
                    "assets": [{"asset_type": "stock", "code": "000001.SZ"}],
                    "start_date": start_date,
                    "end_date": end_date,
                    "frequency": "daily",
                    "adjust": "none",
                },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert "backtest_id" in payload
    assert payload["strategy_name"] == "buy-and-hold"
    assert payload["scope"] == {
        "assets": [{"asset_type": "stock", "code": "000001.SZ"}],
        "start_date": start_date,
        "end_date": end_date,
        "frequency": "daily",
        "adjust": "none",
    }
    _assert_buy_and_hold_backtest_result(payload)


def _assert_buy_and_hold_backtest_result(payload: dict) -> None:
    from app.backtest.costs import DEFAULT_COST

    initial = 1_000_000.0
    fill = DEFAULT_COST.buy_fill_price(10.5)
    quantity = DEFAULT_COST.affordable_quantity(initial, fill)
    fee = DEFAULT_COST.buy_fee(quantity * fill)
    cash = initial - quantity * fill - fee
    end_value = cash + quantity * 10.2

    assert payload["payload"]["asset_count"] == 1
    if "data_preparation" in payload["payload"]:
        assert payload["payload"]["data_preparation"]["stock:000001.SZ"]["status"] == "ready"

    curve = payload["equity_curve"]
    assert [point["trade_date"] for point in curve] == ["20260102", "20260105"]
    # 买入当天就吃成本，所以第一个点已经低于初始资金
    assert curve[0]["value"] == pytest.approx(cash + quantity * 10.5)
    assert curve[0]["return_rate"] == pytest.approx((cash + quantity * 10.5) / initial - 1)
    assert curve[0]["drawdown"] == pytest.approx(0.0)
    assert curve[1]["value"] == pytest.approx(end_value)
    assert curve[1]["return_rate"] == pytest.approx(end_value / initial - 1)

    trades = payload["trades"]
    assert len(trades) == 1
    buy = trades[0]
    assert buy["trade_date"] == "20260102"
    assert buy["asset"] == {"asset_type": "stock", "code": "000001.SZ"}
    assert buy["side"] == "buy"
    assert buy["price"] == pytest.approx(fill)
    assert buy["quantity"] == pytest.approx(quantity)
    assert buy["amount"] == pytest.approx(quantity * fill)
    assert buy["fee"] == pytest.approx(fee)
    assert buy["reason"] == "signal"

    metrics = payload["metrics"]
    assert metrics["initial_value"] == pytest.approx(initial)
    assert metrics["final_value"] == pytest.approx(end_value)
    assert metrics["total_return"] == pytest.approx(end_value / initial - 1)
    assert metrics["max_drawdown"] < 0  # 负数口径
    for key in ("cagr", "volatility", "sharpe", "sortino", "calmar", "exposure", "turnover", "win_rate"):
        assert key in metrics


def test_strategy_run_api_rejects_unknown_strategy(tmp_path) -> None:
    test_app = create_app(Settings(paths=PathSettings(data_dir=tmp_path, result_dir=tmp_path / "results")))
    client = TestClient(test_app)

    response = client.post(
        "/strategy/run",
        json={
            "strategy_name": "missing-strategy",
            "scope": {
                "assets": [{"asset_type": "stock", "code": "000001.SZ"}],
                "start_date": "20260101",
                "end_date": "20260131",
                "frequency": "daily",
                "adjust": "none",
            },
        },
    )

    assert response.status_code == 400
    payload = response.json()
    assert payload["detail"] == "Unknown strategy: missing-strategy"
    assert "backtest_id" in payload
    detail_response = client.get(f"/backtests/{payload['backtest_id']}")
    assert detail_response.status_code == 200
    assert detail_response.json()["status"] == "failed"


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
