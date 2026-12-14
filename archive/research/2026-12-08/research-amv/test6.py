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

print('=== 强度自适应止损（V4 基准）===')
for k in [-1.5, -1.0, -0.5, 0.0, 0.5, 0.75, 1.0, 1.5, 2.0]:
    nav, held, tr = run(px, amv, start=S, dyn_k=k, **V4)
    pf = B.perf(nav, held)
    print(f'k={k:+5.2f}  cagr {pf["cagr"]*100:6.2f}%  mdd {pf["mdd"]*100:6.1f}%  sharpe {pf["sharpe"]:5.2f}  n {len(tr):3d}')

print('\n=== 3 日窗口 ===')
for name, c in [('V4+3日', dict(use3=True, **V4)),
                ('仅3日(e1=e2=99)', dict(use3=True, e1=99.0, e2=99.0, **V4)),
                ('V1+3日', dict(use3=True, use_ma=True, intraday=9.0, intraday_ref='pos_peak', same_day=False))]:
    nav, held, tr = run(px, amv, start=S, **c)
    pf = B.perf(nav, held)
    print(f'{name:<18s} cagr {pf["cagr"]*100:6.2f}%  mdd {pf["mdd"]*100:6.1f}%  sharpe {pf["sharpe"]:5.2f}  n {len(tr):3d}  expo {pf["exposure"]*100:3.0f}%')
