"""回撤归因 v2：标准 peak/trough/recovery 分段 + 归因 + 逐年 + 出场原因。"""

import json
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


def idx_ret(a: str, b: str) -> float:
    pa, pb = idx_close.get(a), idx_close.get(b)
    if not pa or not pb:
        return float("nan")
    return (pb / pa - 1.0) * 100.0


# ---- 标准分段：新高归零即结束一段 ------------------------------------
episodes = []
i = 0
n = len(values)
while i < n:
    if dd[i] > -1e-9:
        i += 1
        continue
    peak_i = i - 1
    trough_i = i
    j = i
    while j < n and dd[j] < -1e-9:
        if dd[j] < dd[trough_i]:
            trough_i = j
        j += 1
    recover = j if j < n else None
    episodes.append((peak_i, trough_i, recover))
    i = j

rows = []
for peak_i, trough_i, recover in episodes:
    depth = dd[trough_i] * 100
    exposure = float(np.mean(held[peak_i:trough_i + 1])) if trough_i > peak_i else 0.0
    rows.append({
        "peak": dates[peak_i], "trough": dates[trough_i],
        "recover": dates[recover] if recover is not None else "未收复",
        "depth": depth, "days": trough_i - peak_i,
        "underwater": (recover - peak_i) if recover is not None else n - peak_i,
        "exposure": exposure * 100,
        "index": idx_ret(dates[peak_i], dates[trough_i]),
        "beta": exposure * idx_ret(dates[peak_i], dates[trough_i]),
    })
ep = pd.DataFrame(rows)
ep["residual"] = ep["depth"] - ep["beta"]
ep = ep.sort_values("depth").reset_index(drop=True)

# ---- 最大回撤段的逐年拆解 -------------------------------------------
worst = ep.iloc[0]
ia = dates.index(worst["peak"])
ib = dates.index(worst["trough"])
sub_rows = []
for y in sorted({d[:4] for d in dates[ia:ib + 1]}):
    ids = [k for k in range(ia, ib + 1) if dates[k].startswith(y)]
    if len(ids) < 2:
        continue
    sub_rows.append({
        "year": y,
        "equity_change": (values[ids[-1]] / values[ids[0]] - 1) * 100,
        "index": idx_ret(dates[ids[0]], dates[ids[-1]]),
        "exposure": float(np.mean(held[ids])) * 100,
    })
sub = pd.DataFrame(sub_rows)

# ---- 出场原因 ---------------------------------------------------------
t = trades.copy()
t["pnl"] = t["ret"] * 100
by_why = t.groupby("exit_why").agg(
    n=("pnl", "size"), mean=("pnl", "mean"), median=("pnl", "median"),
    worst=("pnl", "min"), loss_share=("pnl", lambda s: (s < 0).mean()),
    total=("pnl", "sum"),
).sort_values("mean")

# ---- 逐年 -------------------------------------------------------------
year_rows = []
for y in sorted({d[:4] for d in dates}):
    ids = [i for i, d in enumerate(dates) if d.startswith(y)]
    if len(ids) < 2:
        continue
    year_rows.append({"year": y,
                      "strategy": (values[ids[-1]] / values[ids[0]] - 1) * 100,
                      "index": idx_ret(dates[ids[0]], dates[ids[-1]]),
                      "exposure": float(np.mean(held[ids])) * 100,
                      "maxdd": float(np.min(dd[ids])) * 100})
year = pd.DataFrame(year_rows)

# ---- 持仓期 vs 空仓期的日均收益 --------------------------------------
ret = np.diff(values) / values[:-1]
in_mkt = held[1:] > 0
flat_ret = float(np.mean(ret[~in_mkt]) * 100) if (~in_mkt).any() else 0.0
long_ret = float(np.mean(ret[in_mkt]) * 100) if in_mkt.any() else 0.0

out = {
    "metrics": {k: float(v) for k, v in m.items()},
    "episodes": ep.to_dict("records"),
    "worst_sub": sub.to_dict("records"),
    "by_exit": by_why.reset_index().to_dict("records"),
    "years": year.to_dict("records"),
    "daily": {"in_market": long_ret, "flat": flat_ret,
              "days_in": int(in_mkt.sum()), "days_flat": int((~in_mkt).sum())},
    "exit_breakdown": result["exit_breakdown"],
}
Path.home().joinpath("private/workspace/dd_attr.json").write_text(
    json.dumps(out, ensure_ascii=False, indent=2, default=float), encoding="utf-8")

Path.home().joinpath("private/workspace/dd_equity.json").write_text(
    json.dumps({"dates": dates, "values": [float(v) for v in values],
                "held": [float(h) for h in held], "dd": [float(v) for v in dd]},
               ensure_ascii=False), encoding="utf-8")

print("metrics", {k: round(v, 4) for k, v in m.items()})
print(f"日均收益：持仓 {long_ret:.4f}% / 空仓 {flat_ret:.4f}%")
print("\n== 最深 8 段 ==")
print(ep.head(8).to_string(index=False, float_format=lambda v: f"{v:.1f}"))
print("\n== 最大回撤段逐年 ==")
print(sub.to_string(index=False, float_format=lambda v: f"{v:.1f}"))
print("\n== 按出场原因 ==")
print(by_why.to_string(float_format=lambda v: f"{v:.2f}"))
print("\n== 逐年 ==")
print(year.to_string(index=False, float_format=lambda v: f"{v:.1f}"))
print("\n== 段数 ==", len(ep), "最深", round(worst["depth"], 1))
