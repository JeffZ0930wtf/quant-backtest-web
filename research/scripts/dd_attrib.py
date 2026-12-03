"""回撤归因：把 b1-gate(10 只, 真实成本, seed 42) 的回撤拆成 市场/选股/摩擦 三块。"""

import json
import math
import random
from pathlib import Path

import numpy as np
import pandas as pd

from app.strategy.amv import DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH, load_amv_series
from app.strategy.b1_gate import load_st_intervals, prepare_bars, run_b1_gate_backtest

SHADOW = dict(shadow_vol_mult=2.0, shadow_range_min=6.0, shadow_shadow_min=2.0,
              shadow_body_ratio=0.45, shadow_high_ratio=0.97)

panel = pd.read_parquet("data/screen/b1_daily_qfq.parquet")
b1: dict = {}
for date, group in panel.groupby("trade_date", sort=False):
    b1[str(date)] = sorted(((str(c), float(s)) for c, s in zip(group["code"], group["score"])),
                           key=lambda item: (-item[1], item[0]))
codes = sorted({c for pairs in b1.values() for c, _ in pairs})
bars = {}
for code in codes:
    path = Path("data") / "stock" / "daily" / f"code={code}" / "data.parquet"
    if path.exists():
        prepared = prepare_bars(pd.read_parquet(path))
        if prepared is not None:
            bars[code] = prepared

idx = pd.read_parquet("data/index/daily/code=000852.SH/data.parquet")
idx["trade_date"] = idx["trade_date"].astype(str)
idx_close = dict(zip(idx["trade_date"], idx["close"].astype(float)))

amv = load_amv_series(DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH)
st = load_st_intervals()
result = run_b1_gate_backtest(
    bars, amv, b1, st_intervals=st, max_positions=10, stop_loss=11.0, big_drop=0.0,
    shadow_exit=True, seed=42, exclude_st=True, white_trim=False, readd_on_signal=False,
    cost_model="real", **SHADOW,
)
dates = result["dates"]
values = np.array(result["values"], dtype=float)
held = np.array(result["held_fraction"], dtype=float)
trades = result["trades"]
m = result["metrics"]

peak = np.maximum.accumulate(values)
dd = values / peak - 1.0

# ---- 回撤分段 ---------------------------------------------------------
episodes = []
i = 1
n = len(values)
while i < n:
    if dd[i] < -0.05 and dd[i - 1] >= dd[i]:
        peak_i = int(np.argmax(values[:i])) if i > 0 else 0
        trough_i = i
        while trough_i + 1 < n and dd[trough_i + 1] < dd[trough_i]:
            trough_i += 1
        deepest = trough_i
        recover = deepest
        while recover + 1 < n and values[recover] < values[peak_i]:
            recover += 1
        episodes.append((peak_i, deepest, recover, dd[deepest]))
        i = recover + 1
    else:
        i += 1

def idx_ret(a: str, b: str) -> float:
    pa, pb = idx_close.get(a), idx_close.get(b)
    if not pa or not pb:
        return float("nan")
    return (pb / pa - 1.0) * 100.0

ep_rows = []
for peak_i, deep_i, rec_i, depth in episodes:
    seg_held = held[peak_i:deep_i + 1]
    ep_rows.append({
        "peak": dates[peak_i], "trough": dates[deep_i],
        "depth": depth * 100, "days": deep_i - peak_i,
        "recover": dates[rec_i] if rec_i < n else "未收复",
        "underwater": rec_i - peak_i,
        "exposure": float(np.mean(seg_held)) if len(seg_held) else 0.0,
        "index_ret": idx_ret(dates[peak_i], dates[deep_i]),
    })
ep = pd.DataFrame(ep_rows).sort_values("depth").head(10)

# ---- 归因：把每段回撤拆成 指数贡献 / 超额 / 摩擦 ----------------------
attr_rows = []
for row in ep_rows:
    if row["depth"] > -5:
        continue
    a, b = row["peak"], row["trough"]
    ia, ib = dates.index(a), dates.index(b)
    seg_vals = values[ia:ib + 1]
    seg_ret = seg_vals[-1] / seg_vals[0] - 1.0
    beta = row["exposure"] * idx_ret(a, b) / 100.0
    attr_rows.append({
        "peak": a, "trough": b, "depth": row["depth"],
        "portfolio": seg_ret * 100, "exposure": row["exposure"] * 100,
        "index": idx_ret(a, b),
        "beta_part": beta * 100, "residual": (seg_ret - beta) * 100,
    })
attr = pd.DataFrame(attr_rows)

# ---- 按出场原因的盈亏 -------------------------------------------------
t = trades.copy()
if len(t):
    t["pnl_pct"] = t["ret"] * 100
    by_why = t.groupby("exit_why").agg(
        n=("pnl_pct", "size"), mean=("pnl_pct", "mean"), median=("pnl_pct", "median"),
        worst=("pnl_pct", "min"), loss_share=("pnl_pct", lambda s: (s < 0).mean()),
    ).sort_values("mean")
else:
    by_why = pd.DataFrame()

# ---- 逐年 -------------------------------------------------------------
year_rows = []
years = sorted({d[:4] for d in dates})
for y in years:
    ids = [i for i, d in enumerate(dates) if d.startswith(y)]
    if len(ids) < 2:
        continue
    a, b = ids[0], ids[-1]
    s_ret = values[b] / values[a] - 1.0
    i_ret = idx_ret(dates[a], dates[b])
    year_rows.append({"year": y, "strategy": s_ret * 100, "index": i_ret,
                      "exposure": float(np.mean(held[ids])) * 100,
                      "maxdd": float(np.min(dd[ids])) * 100})
year = pd.DataFrame(year_rows)

out = {
    "metrics": {k: float(v) for k, v in m.items()},
    "episodes": ep.to_dict("records"),
    "attribution": attr.to_dict("records"),
    "by_exit": by_why.reset_index().to_dict("records"),
    "years": year.to_dict("records"),
    "exit_breakdown": result["exit_breakdown"],
    "trades": int(len(t)),
}
Path.home().joinpath("private/workspace/dd_attr.json").write_text(
    json.dumps(out, ensure_ascii=False, indent=2, default=float), encoding="utf-8")

print("metrics", {k: round(v, 4) for k, v in m.items()})
print("\n== 回撤前 10 段 ==")
print(ep.to_string(index=False, float_format=lambda v: f"{v:.1f}"))
print("\n== 归因 ==")
print(attr.to_string(index=False, float_format=lambda v: f"{v:.1f}"))
print("\n== 按出场原因 ==")
print(by_why.to_string(float_format=lambda v: f"{v:.2f}"))
print("\n== 逐年 ==")
print(year.to_string(index=False, float_format=lambda v: f"{v:.1f}"))
