"""B1 + 0AMV 闸门策略的单元测试（合成行情，不依赖本地数据）。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.screener.b1_panel import compute_b1_rows
from app.strategy.b1_gate import prepare_bars, run_b1_gate_backtest

START = pd.Timestamp("2020-01-01")


def make_frame(closes, volumes=None, *, start=START) -> pd.DataFrame:
    closes = [float(c) for c in closes]
    dates = pd.bdate_range(start, periods=len(closes))
    volumes = [1_000_000.0] * len(closes) if volumes is None else [float(v) for v in volumes]
    return pd.DataFrame(
        {
            "trade_date": [d.strftime("%Y%m%d") for d in dates],
            "open": closes,
            "high": closes,
            "low": closes,
            "close": closes,
            "volume": volumes,
            "amount": [c * v for c, v in zip(closes, volumes)],
        }
    )


def make_amv(periods: int = 60) -> pd.Series:
    """前 30 天横盘，第 31 天 +5%（开闸），第 46 天 −4%（关闸）。"""
    values = [100.0] * periods
    for i in range(30, periods):
        values[i] = 105.0
    values[45] = 105.0 * 0.96
    for i in range(46, periods):
        values[i] = values[45]
    dates = pd.bdate_range(START, periods=periods)
    return pd.Series(values, index=dates)


def make_amv_hold(periods: int = 140) -> pd.Series:
    """第 31 天 +5% 开闸之后一直开着（不再出现离场信号）。"""
    values = [100.0] * periods
    for i in range(30, periods):
        values[i] = 105.0
    dates = pd.bdate_range(START, periods=periods)
    return pd.Series(values, index=dates)


def flat_universe(periods: int = 60, codes=("600000.SH",)) -> dict:
    return {code: prepare_bars(make_frame([10.0] * periods)) for code in codes}


def b1_every_day(bars: dict, periods: int = 60) -> dict:
    dates = [str(int(d)) for d in bars[list(bars)[0]]["dates"]]
    pairs = [(code, 1.5) for code in bars]
    return {date: list(pairs) for date in dates[:periods]}


def test_compute_b1_rows_detects_volume_pattern():
    n = 140
    closes = [10.0 + 0.05 * i + 0.35 * np.sin(i / 2.5) for i in range(n)]
    volumes = []
    for i in range(n):
        rising = i == 0 or closes[i] >= closes[i - 1]
        volumes.append(2_000_000.0 if rising else 800_000.0)
    volumes[-1] = 400_000.0  # 最后一天缩量
    closes[-1] = 10.0 + 0.05 * (n - 1) + 1.0  # 最后一天上涨
    rows = compute_b1_rows(make_frame(closes, volumes))
    assert len(rows) > 0
    assert (rows["score"] > 1.0).all()


def test_prepare_bars_bull_line_below_price_in_uptrend():
    bars = prepare_bars(make_frame(list(np.linspace(10.0, 20.0, 80))))
    assert bars is not None
    assert bars["close"][-1] > bars["bull"][-1] > 0


def test_gate_blocks_entries_after_exit_signal():
    bars = flat_universe()
    b1 = b1_every_day(bars)
    result = run_b1_gate_backtest(bars, make_amv(), b1, ma_window=3, hold_days=99, min_gain=99.0)
    frame = result["trades"]
    assert len(frame) > 0
    # 第 46 天关闸之后再没有新的买入（entry_date 全部 < 20200302 附近）
    last_entry = max(frame["entry_date"])
    assert last_entry < str(int(bars["600000.SH"]["dates"][45]))


def test_hold_3d_exit_when_no_gain():
    bars = flat_universe()
    b1 = b1_every_day(bars)
    result = run_b1_gate_backtest(bars, make_amv(), b1, ma_window=3, hold_days=3, min_gain=3.0)
    reasons = result["trades"]["exit_why"].tolist()
    assert "hold_3d" in reasons
    first = result["trades"].iloc[0]
    assert first["days"] == 3


def test_three_slots_and_equal_weights():
    codes = ("600000.SH", "600001.SH", "600002.SH", "600003.SH", "600004.SH")
    bars = flat_universe(codes=codes)
    b1 = b1_every_day(bars)
    result = run_b1_gate_backtest(bars, make_amv(), b1, ma_window=3, hold_days=99, min_gain=99.0)
    first_day = result["trades"]["entry_date"].min()
    same_day = result["trades"][result["trades"]["entry_date"] == first_day]
    assert len(same_day) <= 3
    amounts = (same_day["shares"] * same_day["entry_price"]).tolist()
    assert max(amounts) / min(amounts) < 1.02


def test_ma_break_exit_after_two_closes_below_bull():
    closes = [10.0] * 100 + [9.6, 9.3, 9.0]
    closes += [9.0] * (140 - len(closes))
    bars = {"600000.SH": prepare_bars(make_frame(closes))}
    b1 = b1_every_day(bars)
    result = run_b1_gate_backtest(
        bars, make_amv_hold(140), b1, ma_window=3, hold_days=99, min_gain=99.0, big_drop=-99.0
    )
    reasons = set(result["trades"]["exit_why"])
    assert "ma_break" in reasons


def test_big_drop_exit_on_volume_spike():
    closes = [10.0] * 40
    volumes = [1_000_000.0] * 40
    closes += [10.0]
    volumes += [1_000_000.0]
    closes += [9.4]  # 单日 −6%
    volumes += [5_000_000.0]  # 5 倍量
    closes += [9.4] * (60 - len(closes))
    volumes += [1_000_000.0] * (60 - len(volumes))
    bars = {"600000.SH": prepare_bars(make_frame(closes, volumes))}
    b1 = b1_every_day(bars)
    result = run_b1_gate_backtest(
        bars,
        make_amv(),
        b1,
        ma_window=3,
        hold_days=99,
        min_gain=99.0,
        big_drop=-5.0,  # 默认已关闭「放量大阴线清仓」，这条用例单独打开
    )
    assert "big_drop" in set(result["trades"]["exit_why"])


def test_rerun_with_same_seed_is_identical():
    codes = tuple(f"6000{i:02d}.SH" for i in range(6))
    bars = flat_universe(codes=codes)
    b1 = b1_every_day(bars)
    first = run_b1_gate_backtest(bars, make_amv(), b1, ma_window=3, hold_days=5, min_gain=50.0)
    second = run_b1_gate_backtest(bars, make_amv(), b1, ma_window=3, hold_days=5, min_gain=50.0)
    assert first["values"] == pytest.approx(second["values"])
    assert first["trades"]["code"].tolist() == second["trades"]["code"].tolist()
