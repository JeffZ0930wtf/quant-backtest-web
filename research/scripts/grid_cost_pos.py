"""真实成本 + J<13 + 前复权：3~10、12、15、20 只 × 100 个随机种子。"""

import math
import random
import time
from pathlib import Path

import pandas as pd

from app.strategy.amv import DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH, load_amv_series
from app.strategy.b1_gate import load_st_intervals, prepare_bars, run_b1_gate_backtest

N_SEEDS = 100
SEEDS = random.Random(20251203).sample(range(1, 1_000_000), N_SEEDS)
SHADOW = dict(shadow_vol_mult=2.0, shadow_range_min=6.0, shadow_shadow_min=2.0,
              shadow_body_ratio=0.45, shadow_high_ratio=0.97)
WINDOWS = {"full": (None, None), "recent": ("20240101", "20261231")}
POSITIONS = [3, 4, 5, 6, 7, 8, 9, 10, 12, 15, 20]

panel = pd.read_parquet("data/screen/b1_daily_qfq.parquet")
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
    path = Path("data") / "stock" / "daily" / f"code={code}" / "data.parquet"
    if not path.exists():
        continue
    prepared = prepare_bars(pd.read_parquet(path))
    if prepared is not None:
        bars[code] = prepared
print("bars", len(bars), f"{time.time()-started:.0f}s", flush=True)

amv = load_amv_series(DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH)
st_intervals = load_st_intervals()

rows = []
for window, (start, end) in WINDOWS.items():
    for positions in POSITIONS:
        for seed in SEEDS:
            result = run_b1_gate_backtest(
                bars, amv, b1, st_intervals=st_intervals, start=start, end=end,
                max_positions=positions, stop_loss=11.0, big_drop=0.0,
                shadow_exit=True, seed=seed, exclude_st=True,
                white_trim=False, readd_on_signal=False,
                cost_model="real", **SHADOW,
            )
            m = result["metrics"]
            rows.append({"window": window, "positions": positions, "seed": seed,
                         "cagr": m["cagr"], "mdd": m["max_drawdown"],
                         "total": m["total_return"], "sharpe": m["sharpe"],
                         "win": m["win_rate"], "trades": m["trade_count"],
                         "exposure": m["exposure"]})
        sub = pd.DataFrame([r for r in rows if r["window"] == window and r["positions"] == positions])
        print(f"{window:6s} pos={positions:2d} mean {sub['cagr'].mean()*100:6.2f}% "
              f"median {sub['cagr'].median()*100:6.2f}% mdd {sub['mdd'].mean()*100:7.2f}% "
              f"{time.time()-started:.0f}s", flush=True)

frame = pd.DataFrame(rows)
out = Path.home() / "private" / "workspace"
frame.to_csv(out / "cost_pos_raw.csv", index=False)

agg = frame.groupby(["window", "positions"]).agg(
    mean=("cagr", "mean"), sd=("cagr", "std"), median=("cagr", "median"),
    p10=("cagr", lambda s: s.quantile(0.1)), p90=("cagr", lambda s: s.quantile(0.9)),
    positive=("cagr", lambda s: (s > 0).mean()), mdd=("mdd", "mean"),
    win=("win", "mean"), trades=("trades", "mean"), exposure=("exposure", "mean"),
).reset_index()
agg["se"] = agg["sd"] / math.sqrt(N_SEEDS)
agg.to_csv(out / "cost_pos_agg.csv", index=False)
print(agg.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
