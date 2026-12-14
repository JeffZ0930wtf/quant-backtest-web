"""ST 剔除与两段式止损的回归测试。"""

from __future__ import annotations

import pandas as pd

from app.strategy.b1_gate import _is_st, prepare_bars, run_b1_gate_backtest

START = pd.Timestamp("2020-01-01")


def make_frame(closes, start=START) -> pd.DataFrame:
    closes = [float(c) for c in closes]
    dates = pd.bdate_range(start, periods=len(closes))
    return pd.DataFrame(
        {
            "trade_date": [d.strftime("%Y%m%d") for d in dates],
            "open": closes,
            "high": closes,
            "low": closes,
            "close": closes,
            "volume": [1_000_000.0] * len(closes),
            "amount": [c * 1_000_000.0 for c in closes],
        }
    )


def make_amv_open(periods: int = 60) -> pd.Series:
    values = [100.0] * periods
    for i in range(30, periods):
        values[i] = 105.0
    return pd.Series(values, index=pd.bdate_range(START, periods=periods))


def b1_all(bars: dict, periods: int = 60) -> dict:
    dates = [str(int(d)) for d in bars[list(bars)[0]]["dates"]]
    pairs = [(code, 1.5) for code in bars]
    return {date: list(pairs) for date in dates[:periods]}


def test_is_st_uses_intervals() -> None:
    intervals = {"600000.SH": [(20200101, 20200201)]}
    assert _is_st("600000.SH", 20200115, intervals) is True
    assert _is_st("600000.SH", 20200202, intervals) is False
    assert _is_st("600001.SH", 20200115, intervals) is False
    assert _is_st("600000.SH", 20200115, None) is False


def test_second_day_confirmation_stop() -> None:
    # 第 31 天开闸买入 10 元；第 32 天 8.8（−12%）只登记；第 33 天 8.7 仍在线下 → 第 33 天确认止损
    bars = {"600000.SH": prepare_bars(make_frame([10.0] * 31 + [8.8, 8.7] + [8.7] * 26))}
    result = run_b1_gate_backtest(
        bars,
        make_amv_open(),
        b1_all(bars, 60),
        initial_cash=1_000_000.0,
        max_positions=1,
        hold_days=999,
        min_gain=3.0,
        stop_loss=10.0,
        exclude_st=False,
    )
    trades = result["trades"]
    assert isinstance(trades, pd.DataFrame)
    assert not trades.empty
    stop = trades[trades["exit_why"] == "stop_loss"]
    assert len(stop) == 1, trades["exit_why"].tolist()
    assert int(stop.iloc[0]["days"]) >= 2


def test_rebound_cancels_stop() -> None:
    # 第 32 天 8.8（−12%）登记；第 33 天 9.2 回到 −10% 线上方 → 反包，不触发 stop_loss
    bars = {"600000.SH": prepare_bars(make_frame([10.0] * 31 + [8.8, 9.2] + [9.2] * 26))}
    result = run_b1_gate_backtest(
        bars,
        make_amv_open(),
        b1_all(bars, 60),
        initial_cash=1_000_000.0,
        max_positions=1,
        hold_days=999,
        min_gain=3.0,
        stop_loss=10.0,
        exclude_st=False,
    )
    trades = result["trades"]
    assert isinstance(trades, pd.DataFrame)
    if not trades.empty:
        assert "stop_loss" not in trades["exit_why"].tolist()


def test_st_filter_skips_candidate() -> None:
    bars = {"600000.SH": prepare_bars(make_frame([10.0] * 60))}
    st_intervals = {"600000.SH": [(20200101, 20201231)]}
    result = run_b1_gate_backtest(
        bars,
        make_amv_open(),
        b1_all(bars, 60),
        initial_cash=1_000_000.0,
        max_positions=5,
        hold_days=999,
        stop_loss=10.0,
        exclude_st=True,
        st_intervals=st_intervals,
    )
    assert result["trades"].empty
    assert result["exit_breakdown"] == {}
