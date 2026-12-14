import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run, show

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
amv = B.load_amv()
px = B.load_px('etf512100_qfq')
S = '2016-11-04'

print('--- V0 must reproduce the v1 engine: 65.7% / 5.34% ---')
show('V0 baseline', run(px, amv, use_ma=False, intraday=None, same_day=False, start=S))

print('\n--- MA length sweep (with MA exit, no intraday) ---')
for m in [5, 8, 10, 13, 20, 30]:
    show(f'MA{m}', run(px, amv, ma=m, use_ma=True, intraday=None, same_day=False, start=S))

print('\n--- pos-peak trailing stop sweep (on top of MA13) ---')
for s_ in [1.5, 2.3, 3.0, 4.0, 5.0, 6.0, 8.0]:
    show(f'peak-stop {s_}%', run(px, amv, use_ma=True, intraday=s_, intraday_ref='pos_peak',
                                same_day=False, start=S))

print('\n--- day-high stop sweep (literal rule) ---')
for s_ in [1.5, 2.3, 3.0, 4.0, 5.0]:
    show(f'dayhigh-stop {s_}%', run(px, amv, use_ma=True, intraday=s_, intraday_ref='day_high',
                                    same_day=False, start=S))

print('\n--- cost sensitivity on the main candidates ---')
for tag, kw in [('V1 MA13', dict(use_ma=True, intraday=None, same_day=False)),
                ('V1+1450', dict(use_ma=True, intraday=None, same_day=True)),
                ('V1+peak4%', dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False))]:
    for cb in [2, 5, 10]:
        nav, held, tr = run(px, amv, cost_bps=cb, start=S, **kw)
        pf = B.perf(nav, held)
        print(f'{tag:12s} cost {cb:2d}bp  cagr {pf["cagr"]*100:5.2f}%  mdd {pf["mdd"]*100:6.1f}%  sharpe {pf["sharpe"]:5.2f}')
