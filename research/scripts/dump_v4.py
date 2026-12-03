"""导出 v4 基准（12 只、seed 42）的完整净值曲线与统计。"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from app.strategy.amv import DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH, load_amv_series
from app.strategy.b1_gate import load_st_intervals, prepare_bars, run_b1_gate_backtest

SHADOW = dict(shadow_vol_mult=2.0, shadow_range_min=6.0, shadow_shadow_min=2.0,
              shadow_body_ratio=0.45, shadow_high_ratio=0.97)

panel = pd.read_parquet("data/screen/b1_daily_qfq.parquet")
b1 = {}
for date, group in panel.groupby("trade_date", sort=False):
    b1[str(date)] = sorted(((str(c), float(s)) for c, s in zip(group["code"], group["score"])),
                           key=lambda it: (-it[1], it[0]))
codes = sorted({c for pairs in b1.values() for c, _ in pairs})
bars = {}
for code in codes:
    fp = Path("data") / "stock" / "daily" / f"code={code}" / "data.parquet"
    if fp.exists():
        b = prepare_bars(pd.read_parquet(fp))
        if b is not None:
            bars[code] = b
amv = load_amv_series(DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH)
st = load_st_intervals()

res = run_b1_gate_backtest(bars, amv, b1, st_intervals=st, max_positions=12, stop_loss=11.0,
                           big_drop=0.0, shadow_exit=True, seed=42, exclude_st=True,
                           white_trim=False, readd_on_signal=False, cost_model="real",
                           amv_liquidate=True, **SHADOW)
dates = [str(d) for d in res["dates"]]
vals = np.asarray(res["values"], dtype=float)
vals = vals / vals[0]

idx = None
for cand in ("data/index/daily/code=000852.SH/data.parquet",
             "data/index/daily/code=000852/data.parquet"):
    fp = Path(cand)
    if fp.exists():
        try:
            df = pd.read_parquet(fp)
            df["trade_date"] = df["trade_date"].astype(str)
            s = df.set_index("trade_date")["close"].reindex(dates).ffill()
            if s.notna().sum() > len(dates) * 0.8:
                idx = (s / s.dropna().iloc[0]).tolist()
        except Exception as exc:  # noqa
            print("index failed", exc)
        break

peak = np.maximum.accumulate(vals)
dd = vals / peak - 1.0
yearly = {}
for d, v in zip(dates, vals):
    yearly.setdefault(d[:4], [None, None])
    if yearly[d[:4]][0] is None:
        yearly[d[:4]][0] = v
    yearly[d[:4]][1] = v

trades = res["trades"].to_dict("records") if isinstance(res["trades"], pd.DataFrame) else res["trades"]
by = {}
for t in trades:
    by[t["exit_why"]] = by.get(t["exit_why"], 0) + 1

out = {"dates": dates, "values": vals.tolist(), "index": idx, "dd": dd.tolist(),
       "metrics": res["metrics"], "exit_breakdown": by,
       "yearly": {y: (a, b) for y, (a, b) in yearly.items()},
       "held_fraction": 0.0}
p = Path.home() / "private/workspace/v4_curve.json"
p.write_text(json.dumps(out, ensure_ascii=False, default=float))
print("wrote", p, len(dates), "points", "index", idx is not None)
print({k: round(float(v), 4) for k, v in res["metrics"].items() if isinstance(v, (int, float))})
