"""amv-scale 单元测试：分批减仓的四种场景 + 与基准的关系。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.strategy.amv import run_amv_backtest
from app.strategy.amv_scale import (
    SCALE_PARAMETER_DEFAULTS,
    AmvScaleStrategy,
    run_amv_scale_backtest,
)
from app.strategy.registry import get_strategy, get_strategy_parameters


def _frame(closes: list[float], opens: list[float] | None = None) -> pd.DataFrame:
    index = pd.bdate_range("2024-01-01", periods=len(closes))
    open_ = opens if opens is not None else closes
    return pd.DataFrame(
        {
            "open": open_,
            "high": [c * 1.005 for c in closes],
            "low": [c * 0.995 for c in closes],
            "close": closes,
            "volume": [1_000_000.0] * len(closes),
            "amount": [c * 1_000_000.0 for c in closes],
        },
        index=index,
    )


def _amv(levels: list[float]) -> pd.Series:
    index = pd.bdate_range("2024-01-01", periods=len(levels))
    return pd.Series(levels, index=index, dtype=float)


def _flat_then_jump(n: int = 40, jump_at: int = 25, jump: float = 1.05) -> list[float]:
    """前 ``jump_at`` 天恒为 100（把 MA 拉平），当天 +5% 触发入场。"""
    levels = [100.0] * jump_at
    levels.append(100.0 * jump)
    while len(levels) < n:
        levels.append(levels[-1])
    return levels


def test_scale_sells_on_rebound_and_finishes():
    """-2.3% 且未破均线 → 之后每个 0AMV 反弹日卖 1/tranches。"""
    n = 40
    closes = [10.0] * n
    levels = _flat_then_jump(n)

    # 第 26 根：-2.5%（105 → 102.375，仍在被拉平的 MA10 之上），之后每天 +0.4% 反弹
    for step in range(26, n):
        levels[step] = levels[step - 1] * (0.975 if step == 26 else 1.004)

    frame = _frame(closes)
    amv = _amv(levels)
    _, _, trades = run_amv_scale_backtest(
        frame, amv, entry_threshold=4.0, peak_stop=0.0, tranches=3, cost_bps=0.0
    )
    assert len(trades) == 1
    row = trades.iloc[0]
    assert row["entry_why"] == "1450"
    assert int(row["scale_legs"]) == 3
    assert row["exit_why"] == "scale"
    assert [leg["fraction"] for leg in row["legs"]] == pytest.approx([1 / 3, 1 / 3, 1 / 3], abs=1e-6)


def test_scale_tranches_count():
    """tranches=4 时卖 4 笔后清空；tranches=1 一笔清空。"""
    n = 30
    closes = [10.0] * n
    levels = _flat_then_jump(n, jump_at=20)
    for step in range(21, n):
        levels[step] = levels[step - 1] * (0.975 if step == 21 else 1.004)

    frame = _frame(closes)
    amv = _amv(levels)
    _, _, t4 = run_amv_scale_backtest(
        frame, amv, entry_threshold=4.0, peak_stop=0.0, tranches=4, cost_bps=0.0
    )
    _, _, t1 = run_amv_scale_backtest(
        frame, amv, entry_threshold=4.0, peak_stop=0.0, tranches=1, cost_bps=0.0
    )
    assert int(t4.iloc[0]["scale_legs"]) == 4
    assert int(t1.iloc[0]["scale_legs"]) == 1


def test_ma_break_clears_remaining_position():
    """分批途中跌破均线 → 剩余仓位一次性清掉（exit_why=ma/amv_ma）。"""
    n = 30
    closes = [10.0] * n
    levels = _flat_then_jump(n, jump_at=20)
    for step in range(21, n):
        if step == 21:
            levels[step] = levels[step - 1] * 0.975  # 触发分批
        elif step == 23:
            levels[step] = levels[step - 1] * 0.94  # 跌破 MA → 全清
        else:
            levels[step] = levels[step - 1] * 1.004

    frame = _frame(closes)
    amv = _amv(levels)
    _, _, trades = run_amv_scale_backtest(
        frame, amv, entry_threshold=4.0, peak_stop=0.0, tranches=4, cost_bps=0.0
    )
    row = trades.iloc[0]
    assert int(row["scale_legs"]) <= 4
    assert row["exit_why"] in {"ma", "amv_ma"}


def test_matches_baseline_when_scaling_never_starts():
    """amv_stop 设成 -99（永不触发分批）时，两者应逐日完全一致。"""
    rng = np.random.default_rng(7)
    n = 260
    closes = list(8 * np.exp(np.cumsum(rng.normal(0.0004, 0.011, n))))
    frame = _frame(closes)
    level = 100.0
    levels = [level]
    for _ in range(1, n):
        level *= 1 + rng.normal(0.0002, 0.02)
        levels.append(level)
    amv = _amv(levels)

    nav_a, held_a, trades_a = run_amv_backtest(
        frame, amv, entry_threshold=4.0, peak_stop=0.04, ma_window=10, amv_stop=-99.0, cost_bps=2.0
    )
    nav_b, held_b, trades_b = run_amv_scale_backtest(
        frame,
        amv,
        entry_threshold=4.0,
        peak_stop=0.04,
        ma_window=10,
        amv_stop=-99.0,
        tranches=4,
        cost_bps=2.0,
    )
    assert len(trades_a) == len(trades_b)
    assert np.allclose(nav_a.to_numpy(), nav_b.to_numpy(), atol=1e-12)
    assert (held_a.to_numpy() == held_b.to_numpy()).all()
    assert int(trades_b["scale_legs"].sum()) == 0


def test_registry_exposes_scale_strategy():
    defaults = get_strategy_parameters("amv-scale")
    assert defaults["tranches"] == SCALE_PARAMETER_DEFAULTS["tranches"]
    assert defaults["rebound"] == "amv"

    spec = get_strategy("amv-scale", {"tranches": 3, "rebound": "price"})
    assert isinstance(spec.strategy, AmvScaleStrategy)
    assert spec.strategy.tranches == 3
    assert spec.strategy.rebound == "price"

    with pytest.raises(ValueError):
        get_strategy("amv-scale", {"tranches": 0})
    with pytest.raises(ValueError):
        get_strategy("amv-scale", {"rebound": "volume"})
