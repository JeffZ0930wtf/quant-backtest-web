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

for th in [4.0, 5.0, 6.0, 8.0]:
    nav, held, tr = run(px, amv, start=S, e1=th, e2=th, **V4)
    pf = B.perf(nav, held)
    print(f'入场门槛 {th:>4.1f}%   cagr {pf["cagr"]*100:6.2f}%  mdd {pf["mdd"]*100:6.1f}%  sharpe {pf["sharpe"]:5.2f}  '
          f'expo {pf["exposure"]*100:4.0f}%  n {len(tr):3d}  win {(tr["ret"]>0).mean()*100:4.0f}%  avg {tr["ret"].mean()*100:+5.2f}%')
