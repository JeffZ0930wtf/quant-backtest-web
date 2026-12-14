import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
amv = B.load_amv()
px = B.load_px('etf512100_qfq')
S = '2016-11-04'
V4 = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False)

def yearly(nav):
    out = {}
    prev = nav.iloc[0]
    for y, g in nav.groupby(nav.index.year):
        out[y] = (g.iloc[-1] / prev - 1) * 100
        prev = g.iloc[-1]
    return out

cfgs = {
    'V4 基准': dict(**V4),
    'V4+3日': dict(use3=True, **V4),
    'V4+保本(收盘)': dict(breakeven='eod', **V4),
    'V4+3日+保本(收盘)': dict(use3=True, breakeven='eod', **V4),
}
rows = {}
for k, c in cfgs.items():
    nav, held, tr = run(px, amv, start=S, **c)
    pf = B.perf(nav, held)
    rows[k] = yearly(nav)
    print(f'{k:<20s} cagr {pf["cagr"]*100:6.2f}%  mdd {pf["mdd"]*100:6.1f}%  sharpe {pf["sharpe"]:5.2f}  n {len(tr):3d}  expo {pf["exposure"]*100:3.0f}%')
print()
df = pd.DataFrame(rows).round(1)
print(df.to_string())
