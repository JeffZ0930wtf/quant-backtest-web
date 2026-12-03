"""100 次随机种子的稳定性检验：2~10 只 × {v3, v2} × 100 seeds（全历史）。"""

import math
import random
import time
from pathlib import Path

import numpy as np
import pandas as pd

from app.strategy.amv import DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH, load_amv_series
from app.strategy.b1_gate import load_st_intervals, prepare_bars, run_b1_gate_backtest

N_SEEDS = 100
SEEDS = random.Random(20251203).sample(range(1, 1_000_000), N_SEEDS)
SHADOW = dict(shadow_vol_mult=2.0, shadow_range_min=6.0, shadow_shadow_min=2.0,
              shadow_body_ratio=0.45, shadow_high_ratio=0.97)
POSITIONS = list(range(2, 11))
MODES = ("v3", "v2")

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
print("bars", len(bars), f"{time.time()-started:.0f}s", flush=True)

amv = load_amv_series(DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH)
st_intervals = load_st_intervals()

rows = []
for positions in POSITIONS:
    for seed in SEEDS:
        for mode in MODES:
            result = run_b1_gate_backtest(
                bars, amv, b1, st_intervals=st_intervals,
                max_positions=positions, stop_loss=11.0, big_drop=0.0,
                shadow_exit=True, seed=seed, exclude_st=True,
                white_trim=(mode == "v3"), readd_on_signal=(mode == "v3"),
                **SHADOW,
            )
            m = result["metrics"]
            rows.append({"positions": positions, "seed": seed, "mode": mode,
                         "cagr": m["cagr"], "mdd": m["max_drawdown"],
                         "total": m["total_return"], "sharpe": m["sharpe"],
                         "win": m["win_rate"], "trades": m["trade_count"],
                         "readd": result.get("readd_count", 0)})
    sub = pd.DataFrame([r for r in rows if r["positions"] == positions])
    print(f"pos={positions} done  v3 mean {sub[sub['mode']=='v3']['cagr'].mean()*100:.2f}%  "
          f"v2 mean {sub[sub['mode']=='v2']['cagr'].mean()*100:.2f}%  "
          f"{time.time()-started:.0f}s", flush=True)

frame = pd.DataFrame(rows)
out = Path.home() / "private" / "workspace"
frame.to_csv(out / "s100_raw.csv", index=False)


def welch(a, b):
    va, vb = a.var(ddof=1) / len(a), b.var(ddof=1) / len(b)
    t = (a.mean() - b.mean()) / math.sqrt(va + vb)
    return t, 2 * (1 - 0.5 * (1 + math.erf(abs(t) / math.sqrt(2))))


summary = []
for positions in POSITIONS:
    v3 = frame[(frame.positions == positions) & (frame["mode"] == "v3")]["cagr"]
    v2 = frame[(frame.positions == positions) & (frame["mode"] == "v2")]["cagr"]
    ref = frame[(frame.positions == 3) & (frame["mode"] == "v3")]["cagr"]
    t_v3v2, p_v3v2 = welch(v3.to_numpy(), v2.to_numpy())
    t_ref, p_ref = welch(v3.to_numpy(), ref.to_numpy())
    summary.append({
        "positions": positions,
        "v3_mean": v3.mean(), "v3_sd": v3.std(ddof=1), "v3_se": v3.std(ddof=1) / math.sqrt(len(v3)),
        "v3_min": v3.min(), "v3_max": v3.max(),
        "v2_mean": v2.mean(), "v2_sd": v2.std(ddof=1),
        "diff": v3.mean() - v2.mean(), "t_v3v2": t_v3v2, "p_v3v2": p_v3v2,
        "t_vs_3": t_ref, "p_vs_3": p_ref,
        "win": v3.mean() * 0 + frame[(frame.positions == positions) & (frame["mode"] == "v3")]["win"].mean(),
        "trades": frame[(frame.positions == positions) & (frame["mode"] == "v3")]["trades"].mean(),
        "readd": frame[(frame.positions == positions) & (frame["mode"] == "v3")]["readd"].mean(),
    })

summ = pd.DataFrame(summary)
summ.to_csv(out / "s100_summary.csv", index=False)
print(summ.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
