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

CASES = [
    ('V1  MA13', dict(use_ma=True, intraday=None, same_day=False)),
    ('V4  +峰值4%', dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False)),
    ('V4 +MA回补', dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False, reentry_ma=True)),
    ('V1 +MA回补', dict(use_ma=True, intraday=None, same_day=False, reentry_ma=True)),
    ('V4+回补+1450', dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=True, reentry_ma=True)),
]
idx_all = px['close'][px.index >= pd.Timestamp(S)]
out = {}
for k, kw in CASES:
    nav, held, tr = run(px, amv, start=S, **kw)
    pf = B.perf(nav, held)
    h = held
    yr = nav.index.year
    line = [f'{k:14s} cagr {pf["cagr"]*100:5.2f}%  mdd {pf["mdd"]*100:6.1f}%  sharpe {pf["sharpe"]:5.2f}  '
            f'expo {pf["exposure"]*100:4.0f}%  n {len(tr):3d}']
    for y in [2019, 2021, 2025]:
        m = yr == y
        s = nav[m]; c0 = nav[nav.index < s.index[0]]
        line.append(f'{y} {((s.iloc[-1]/c0.iloc[-1])-1)*100:+6.1f}%')
    print('  '.join(line))
    out[k] = (nav, held, tr)

bh = idx_all / idx_all.iloc[0]
print('买入持有        ', '  '.join([''] * 0))
for y in [2019, 2021, 2025]:
    m = bh.index.year == y
    s = bh[m]; c0 = bh[bh.index < s.index[0]]
    print(f'  {y} 买入持有 {((s.iloc[-1]/c0.iloc[-1])-1)*100:+6.1f}%')
