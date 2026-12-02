"""统一回测入口（``POST /backtest/run``）与策略仓库的回归测试。"""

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

USER_SOURCE = '''from app.strategy.api import Strategy


class ProbeStrategy(Strategy):
    key = "probe"
    label = "探针"
    params = {"window": 10}

    def on_bar(self, ctx):
        asset = ctx.assets[0]
        window = int(self.param("window", 10))
        history = ctx.history(asset, window + 1)
        if len(history) < window + 1:
            return
        closes = history["close"].to_numpy()
        ma_now = closes[-window:].mean()
        ma_prev = closes[-window - 1 : -1].mean()
        price, prev = closes[-1], closes[-2]
        if not ctx.in_position(asset):
            if price > ma_now and prev <= ma_prev:
                ctx.target_weights({asset: 1.0})
        elif price < ma_now:
            ctx.close_all(reason="ma_break")
'''


MULTI_SOURCE = '''from app.strategy.api import Strategy


class EqualWeightMomentum(Strategy):
    key = "probe-multi"
    label = "多标的动量"
    params = {"window": 10}

    def on_bar(self, ctx):
        window = int(self.param("window", 10))
        targets = {}
        for asset in ctx.assets:
            history = ctx.history(asset, window + 1)
            if len(history) < window + 1:
                continue
            closes = history["close"].to_numpy()
            if closes[-1] > closes[-window:].mean():
                targets[asset] = 1.0 / len(ctx.assets)
        ctx.target_weights(targets)
'''


def _client() -> TestClient:
    return TestClient(create_app())


def _amv_body(**overrides):
    body = {
        "strategy": {"name": "amv-0amv", "params": {"price_source": "reference"}},
        "universe": ["etf:512100.SH"],
        "start_date": "20161104",
        "end_date": "20261130",
        "persist": False,
    }
    body.update(overrides)
    return body


def test_unified_endpoint_reproduces_amv_golden() -> None:
    response = _client().post("/backtest/run", json=_amv_body())
    assert response.status_code == 200, response.text
    data = response.json()
    metrics = data["metrics"]
    assert metrics["trade_count"] == 75
    assert metrics["total_return"] == pytest.approx(3.4386, abs=5e-4)
    assert metrics["cagr"] == pytest.approx(0.1661, abs=3.5e-3)
    assert metrics["max_drawdown"] == pytest.approx(-0.1483, abs=1e-3)
    assert len(data["equity_curve"]) == 2445
    assert data["payload"]["entry"] == "backtest/run"


def test_unified_endpoint_runs_user_source_on_multiple_assets() -> None:
    response = _client().post(
        "/backtest/run",
        json={
            "strategy": {"source": MULTI_SOURCE, "params": {"window": 10}},
            "universe": ["etf:512100.SH", "etf:510500.SH"],
            "start_date": "20210101",
            "end_date": "20241231",
            "persist": False,
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["payload"]["universe"] == ["etf:512100.SH", "etf:510500.SH"]
    assert len(data["equity_curve"]) > 100
    # 用户策略是「每个标的各自择时」，成交里必须出现两个标的
    assets = {trade["asset"]["code"] for trade in data["trades"]}
    assert {"512100.SH", "510500.SH"} <= assets
    assert all(trade["fee"] >= 0 for trade in data["trades"])
    assert all(trade["quantity"] % 100 == 0 or trade["side"] == "sell" for trade in data["trades"])


def test_backtest_rejects_unknown_universe() -> None:
    response = _client().post("/backtest/run", json=_amv_body(universe=["etf:999999.SH"]))
    assert response.status_code == 400
    assert "本地缺少日线数据" in response.json()["detail"]


def test_backtest_rejects_bad_strategy_name() -> None:
    response = _client().post("/backtest/run", json=_amv_body(strategy={"name": "no-such"}))
    assert response.status_code == 400
    assert "策略不存在" in response.json()["detail"]


def test_strategies_listing_includes_builtin_and_user() -> None:
    data = _client().get("/strategies").json()
    names = {item["name"] for item in data["strategies"]}
    assert {"amv-0amv", "buy-and-hold", "ma5-cross"} <= names
    assert isinstance(data["user"], list)


def test_strategy_validate_reports_syntax_error_with_line() -> None:
    response = _client().post("/strategies/validate", json={"source": "class X(:\n    pass\n"})
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert any("语法错误" in item for item in body["errors"])


def test_strategy_validate_accepts_template() -> None:
    body = _client().post("/strategies/validate", json={"source": USER_SOURCE}).json()
    assert body["ok"] is True, body
    assert body["preview"] is not None
    assert body["preview"]["bars"] > 0


def test_strategy_crud_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.strategy import loader

    monkeypatch.setattr(loader, "STRATEGY_DIR", tmp_path)
    client = _client()

    saved = client.put("/strategies/probe", json={"source": USER_SOURCE})
    assert saved.status_code == 200, saved.text
    assert saved.json()["strategy"]["label"] == "探针"

    listing = client.get("/strategies").json()["user"]
    assert any(item["key"] == "probe" for item in listing)

    source = client.get("/strategies/probe").json()["source"]
    assert "ProbeStrategy" in source

    # 保存前会编译：坏代码不落盘
    broken = client.put("/strategies/probe", json={"source": "class A(:"})
    assert broken.status_code == 400
    assert client.get("/strategies/probe").json()["source"] == source

    assert client.delete("/strategies/probe").status_code == 200
    assert client.get("/strategies/probe").status_code == 404


def test_strategy_rejects_restricted_import() -> None:
    body = _client().post("/strategies/validate", json={"source": "import os\n"}).json()
    assert body["ok"] is False
    assert any("不允许导入模块" in item for item in body["errors"])

# --- 标的写法与期末记账 ------------------------------------------------

CODE_SOURCE = '''from app.strategy.api import Strategy


class CodeStrategy(Strategy):
    key = "probe-code"

    def on_bar(self, ctx):
        # 直接写代码（不带 type: 前缀）也要能用
        if not ctx.in_position("512100.SH"):
            ctx.buy("512100.SH", weight=0.5)
'''


HOLD_SOURCE = '''from app.strategy.api import Strategy


class HoldForever(Strategy):
    key = "probe-hold"

    def on_bar(self, ctx):
        if not ctx.in_position(ctx.assets[0]):
            ctx.target_weights({ctx.assets[0]: 1.0})
'''


def test_unified_accepts_plain_code_in_strategy() -> None:
    response = _client().post(
        "/backtest/run",
        json={
            "strategy": {"source": CODE_SOURCE},
            "universe": ["etf:512100.SH", "etf:510500.SH"],
            "start_date": "20200101",
            "end_date": "20211231",
            "persist": False,
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()
    codes = {trade["asset"]["code"] for trade in data["trades"]}
    assert codes == {"512100.SH"}
    assert data["metrics"]["trade_count"] >= 1


def test_unified_liquidates_open_position_at_end() -> None:
    data = _client().post(
        "/backtest/run",
        json={
            "strategy": {"source": HOLD_SOURCE},
            "universe": ["etf:512100.SH"],
            "start_date": "20170101",
            "end_date": "20181231",
            "persist": False,
        },
    ).json()
    trades = data["trades"]
    assert trades[-1]["side"] == "sell"
    assert trades[-1]["reason"] == "eod"
    assert data["metrics"]["trade_count"] == 1
    assert 0.95 <= data["metrics"]["exposure"] <= 1.0


def test_unified_reports_partial_exposure() -> None:
    data = _client().post(
        "/backtest/run",
        json={
            "strategy": {"source": CODE_SOURCE},
            "universe": ["etf:512100.SH"],
            "start_date": "20190101",
            "end_date": "20211231",
            "persist": False,
        },
    ).json()
    # 只在第一根 bar 买一次，之后不再调仓：持仓天数占比应显著小于 1
    assert 0.2 < data["metrics"]["exposure"] < 1.0


def test_unified_rejects_asset_outside_universe() -> None:
    response = _client().post(
        "/backtest/run",
        json={
            "strategy": {"source": CODE_SOURCE},
            "universe": ["etf:510300.SH"],
            "start_date": "20200101",
            "end_date": "20201231",
            "persist": False,
        },
    )
    assert response.status_code == 400
    assert "universe" in response.json()["detail"]
