"""B1选股（preset）测试：表达式、后置条件、API 与端到端。"""

from __future__ import annotations

import math

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.indicators.expression import compute
from app.screener.presets import B1_EXPRESSION, get_preset, list_presets, volume_trend_score
from app.screener.screen import PanelScreener
from app.main import create_app


def _frame(n: int = 91, *, last_volume: float = 600.0, up_volume: float = 2000.0, down_volume: float = 900.0):
    """构造一条「稳步上涨 + 上涨日放量 / 下跌日缩量」的行情。"""
    dates = pd.bdate_range("2025-01-01", periods=n)
    price = 10.0
    rows = []
    for index in range(n):
        down = index % 3 == 2
        price = price * (0.997 if down else 1.009)
        volume = down_volume if down else up_volume
        if index == n - 1:
            volume = last_volume
        rows.append(
            {
                "trade_date": dates[index].strftime("%Y%m%d"),
                "open": round(price * 0.999, 4),
                "high": round(price * 1.004, 4),
                "low": round(price * 0.995, 4),
                "close": round(price, 4),
                "volume": float(volume),
                "amount": float(volume) * price,
            }
        )
    return pd.DataFrame(rows)


def _frame_oversold(n_up: int = 120, *, up: float = 0.0075, last_volume: float = 300.0):
    """稳步上涨（每 5 天回一小口）后连跌两天：J 掉到 13 以下，但收盘仍在多空线上方。"""
    drops = (-0.03, -0.02)
    n = n_up + len(drops)
    dates = pd.bdate_range("2025-01-01", periods=n)
    price = 10.0
    rows = []
    for index in range(n):
        if index < n_up:
            if index % 5 == 4:
                price *= 1 - 0.002
                volume = 900.0
            else:
                price *= 1 + up
                volume = 2000.0
        else:
            price *= 1 + drops[index - n_up]
            volume = 900.0
        if index == n - 1:
            volume = last_volume
        rows.append(
            {
                "trade_date": dates[index].strftime("%Y%m%d"),
                "open": round(price * 0.999, 4),
                "high": round(price * 1.004, 4),
                "low": round(price * 0.995, 4),
                "close": round(price, 4),
                "volume": float(volume),
                "amount": float(volume) * price,
            }
        )
    return pd.DataFrame(rows)


def test_volume_trend_score_positive():
    frame = _frame()
    score = volume_trend_score(frame, frame["trade_date"].iloc[-1])
    assert score is not None
    assert 2.0 < score < 2.5  # 2000 / 900 ≈ 2.22


def test_volume_trend_score_rejects_heavy_down_volume():
    frame = _frame(up_volume=800.0, down_volume=1200.0)
    assert volume_trend_score(frame, frame["trade_date"].iloc[-1]) is None


def test_volume_trend_score_needs_both_sides():
    frame = _frame().copy()
    # 把最近 20 天全部改成上涨，下跌日不足 min_days → 不满足
    tail = frame.tail(21).index
    dates = frame.loc[tail, "trade_date"].tolist()
    for i, index in enumerate(tail):
        frame.loc[index, "close"] = float(frame.loc[index, "close"]) * (1 + 0.01 * (i + 1))
    assert dates
    assert volume_trend_score(frame, frame["trade_date"].iloc[-1]) is None


def test_volume_trend_score_accepts_vol_column():
    frame = _frame().rename(columns={"volume": "vol"})
    score = volume_trend_score(frame, frame["trade_date"].iloc[-1])
    assert score is not None and score > 2.0


def test_b1_expression_is_true_on_qualifying_frame():
    frame = _frame_oversold()
    series = compute(B1_EXPRESSION, frame, {"j_max": 13.0})
    assert bool(series.iloc[-1]) is True


def test_b1_expression_requires_oversold_j():
    # 同样的上涨结构，但 J 在高位 → 不命中
    frame = _frame_oversold()
    rising = _frame()
    assert bool(compute(B1_EXPRESSION, frame, {"j_max": 13.0}).iloc[-1]) is True
    assert bool(compute(B1_EXPRESSION, rising, {"j_max": 13.0}).iloc[-1]) is False
    # 默认 j_max = 13，条件表 5 条
    preset = get_preset("b1")
    assert float(preset.defaults["j_max"]) == 13.0
    assert preset.defaults["ratio"] == 1.5
    assert len(preset.conditions) == 6
    assert any("J" in item for item in preset.conditions)
    assert any("-2%" in item and "+2%" in item for item in preset.conditions)
    assert any("1.5 倍" in item for item in preset.conditions)


def test_b1_expression_false_when_last_bar_volume_spikes():
    frame = _frame_oversold(last_volume=9000.0)
    series = compute(B1_EXPRESSION, frame, {"j_max": 13.0})
    assert bool(series.iloc[-1]) is False


def test_get_preset_and_list():
    preset = get_preset("b1")
    assert preset.name == "B1选股"
    assert preset.post_filter == "b1_rules"
    assert preset.key in [item["key"] for item in list_presets()]
    with pytest.raises(ValueError):
        get_preset("nonexistent")


@pytest.fixture()
def client():
    return TestClient(create_app())


def test_screen_presets_endpoint(client):
    body = client.get("/screen/presets")
    assert body.status_code == 200
    keys = [item["key"] for item in body.json()["presets"]]
    assert "b1" in keys


def test_run_screen_unknown_preset_returns_400(client):
    body = client.post("/screen/run", json={"preset": "nope", "as_of": "20261201", "limit": 5})
    assert body.status_code == 400
    assert "不认识的选股规则" in body.json()["detail"]


def test_run_screen_rejects_conflicting_expression(client):
    body = client.post(
        "/screen/run",
        json={"preset": "b1", "expression": "close > 1", "as_of": "20261201", "limit": 5},
    )
    assert body.status_code == 400
    assert "不要同时自定义表达式" in body.json()["detail"]


def test_screener_runs_b1_end_to_end(tmp_path):
    from app.data.storage.parquet_store import MarketDataStore
    from app.market.scope import AssetType

    store = MarketDataStore(tmp_path)
    frame = _frame_oversold()
    # Preserve the exact inclusive -2% endpoint despite the fixture's normal
    # four-decimal display rounding.
    frame.loc[frame.index[-1], "close"] = frame.loc[frame.index[-2], "close"] * 0.98
    frame.loc[frame.index[-1], "open"] = frame.loc[frame.index[-1], "close"] * 0.999
    frame.loc[frame.index[-1], "high"] = frame.loc[frame.index[-1], "close"] * 1.004
    frame.loc[frame.index[-1], "low"] = frame.loc[frame.index[-1], "close"] * 0.995
    store.write_daily_bars(frame, code="600000.SH", asset_type=AssetType.STOCK)

    screener = PanelScreener(data_dir=tmp_path)
    day = frame["trade_date"].iloc[-1]
    result = screener.screen(day, "", universe=["600000.SH"], preset="b1", use_cache=False)
    assert result.preset == "b1"
    assert result.count == 1
    assert result.rows[0].code == "600000.SH"
    # 分数是「放量/缩量」强度，而不是 1.0 之类的布尔值
    assert not math.isclose(result.rows[0].score or 0.0, 1.0)
