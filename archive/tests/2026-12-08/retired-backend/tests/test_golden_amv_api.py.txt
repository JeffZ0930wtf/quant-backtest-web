"""金标准回归：通过 HTTP 接口跑 0AMV 终版，核对参考引擎的数字。

这条用例是整个平台的对标锚点：撮合、成本、出场优先级任何一处改动把它弄坏，
都必须先解释清楚再改（契约见 CONTRACT.md）。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from starlette.testclient import TestClient

from app.main import create_app
from app.strategy.amv import DEFAULT_AMV_PATH

pytestmark = pytest.mark.skipif(
    not Path(DEFAULT_AMV_PATH).expanduser().exists(),
    reason="0AMV 参考数据不在本机（..\\amv_bt\\data），跳过金标准回归",
)


def test_amv_golden_numbers_via_http() -> None:
    client = TestClient(create_app())
    body = {
        "strategy_name": "amv-0amv",
        "scope": {
            "assets": [{"asset_type": "etf", "code": "512100.SH"}],
            "start_date": "20161104",
            "end_date": "20261130",
            "adjust": "hfq",
        },
        # reference = 与 ..\amv_bt 参考引擎同一套价格序列（东财前复权 CSV）
        "params": {"peak_stop": 0.04, "ma_window": 10, "price_source": "reference"},
    }

    response = client.post("/strategy/run", json=body)
    assert response.status_code == 200, response.text
    data = response.json()
    metrics = data["metrics"]

    assert data["strategy_name"] == "amv-0amv"
    assert metrics["trade_count"] == 75
    assert metrics["total_return"] == pytest.approx(3.4386, abs=5e-4)
    assert metrics["cagr"] == pytest.approx(0.1661, abs=3.5e-3)
    assert metrics["max_drawdown"] == pytest.approx(-0.1483, abs=1e-3)
    assert metrics["win_rate"] == pytest.approx(0.52, abs=1e-9)
    assert len(data["equity_curve"]) == 2445
    assert data["equity_curve"][0]["trade_date"] == "20161104"
    assert data["equity_curve"][-1]["trade_date"] == "20261130"

    reasons = {trade["reason"] for trade in data["trades"]}
    assert "signal" in reasons
    assert all(trade["quantity"] == pytest.approx(trade["quantity"]) for trade in data["trades"])


def test_amv_strategy_is_listed_with_parameters() -> None:
    client = TestClient(create_app())
    listed = client.get("/strategy").json()["strategies"]
    names = {item["name"] for item in listed}
    assert "amv-0amv" in names

    params = client.get("/strategy/amv-0amv/parameters").json()["parameters"]
    assert params["peak_stop"] == 0.04
    assert params["ma_window"] == 10
    assert params["entry_floor"] == 2.0
