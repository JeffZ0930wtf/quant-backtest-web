"""三种口径对比：A 原样（放量大阴线清仓）/ B 叠加新规则 / C 用新规则替换大阴线。

窗口 2024-01 ~ 2026-12，止损 11%，不含 J<13，3/5/7 个标的 × 10 个种子。
"""
import statistics as st
import time
from pathlib import Path

import pandas as pd

from app.strategy.amv import DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH, load_amv_series
from app.strategy.b1_gate import load_st_intervals, prepare_bars, run_b1_gate_backtest

SEEDS = [1, 3, 7, 11, 23, 42, 77, 123, 999, 2024]
START, END = "20240101", "20261201"
data_dir = Path("data")
panel = pd.read_parquet("data/screen/b1_daily_noj.parquet")
b1: dict = {}
for date, group in panel.groupby("trade_date", sort=False):
    b1[str(date)] = sorted(
        ((str(c), float(s)) for c, s in zip(group["code"], group["score"])),
        key=lambda item: (-item[1], item[0]),
    )
codes = sorted({c for pairs in b1.values() for c, _ in pairs})

bars = {}
started = time.time()
for code in codes:
    path = data_dir / "stock" / "daily" / f"code={code}" / "data.parquet"
    if not path.exists():
        continue
    prepared = prepare_bars(pd.read_parquet(path))
    if prepared is not None:
        bars[code] = prepared
print("bars", len(bars), f"{time.time() - started:.0f}s", flush=True)

amv = load_amv_series(DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH)
st_intervals = load_st_intervals()

VARIANTS = [
    ("A 放量大阴线清仓", True, 1.0),
    ("B 叠加新规则", True, 2.0),
    ("C 新规则替换", False, 2.0),
]

records = []
for name, big_on, shadow_mult in VARIANTS:
    for positions in (3, 5, 7):
        row = []
        for seed in SEEDS:
            result = run_b1_gate_backtest(
                bars,
                amv,
                b1,
                start=START,
                end=END,
                max_positions=positions,
                stop_loss=11.0,
                shadow_exit=True,
                shadow_vol_mult=shadow_mult if big_on is False else 2.0,
                big_drop=-5.0 if big_on else -999.0,
                exclude_st=True,
                st_intervals=st_intervals,
                seed=seed,
            )
            m = result["metrics"]
            row.append((float(m["total_return"]) * 100, float(m["mdd"] if False else m["max_drawdown"]) * 100))
            records.append(
                {
                    "variant": name,
                    "positions": positions,
                    "seed": seed,
                    "total": float(m["total_return"]) * 100,
                    "cagr": float(m["cagr"]) * 100,
                    "mdd": float(m["max_drawdown"]) * 100,
                    "sharpe": float(m["sharpe"]),
                    "trades": int(len(result["trades"])),
                    "win": float(m.get("win_rate", 0)) * 100,
                    "half": int(
                        result["exit_breakdown"].get("shadow_bear", 0)
                        + result["exit_breakdown"].get("shadow_bull", 0)
                    ),
                }
            )
        subset = [r for r in records if r["variant"] == name and r["positions"] == positions]
        print(
            f"{name:14s} pos={positions:2d} 均值 {st.mean(r['total'] for r in subset):7.1f}% "
            f"中位 {st.median(r['total'] for r in subset):7.1f}% 年化 {st.mean(r['cagr'] for r in subset):6.2f}% "
            f"回撤 {st.mean(r['mdd'] for r in subset):7.1f}% SR {st.mean(r['sharpe'] for r in subset):5.2f} "
            f"胜率 {st.mean(r['win'] for r in subset):5.1f}% 减半 {sum(r['half'] for r in subset):3d}",
            flush=True,
        )

pd.DataFrame(records).to_csv("results/variants_shadow.csv", index=False)
print("saved results/variants_shadow.csv")
