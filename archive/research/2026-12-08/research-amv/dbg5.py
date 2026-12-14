import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run
from lever import macd_events, simulate

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
amv = B.load_amv()
px = B.load_px('etf512100_qfq')
nav0, held, tr = run(px, amv, use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False, start='2016-11-04')
up, water, ph = macd_events(amv)
ld = set(up[up & water].index)
nav, ex, blow, ratio = simulate(px, tr, ld, 2.0, 0.05)
r = nav.pct_change()
big = r.abs().sort_values(ascending=False).head(8)
print('最大单日变动:')
for t, v in big.items():
    print(f'  {t.date()}  {v*100:+8.2f}%  nav {nav[t]:.4f}  ex {ex[t]:.2f}  1x当日 {nav0.pct_change()[t]*100:+6.2f}%')
print('\nnav 曲线抽样:')
for t in ['2017-09-01', '2020-02-07', '2020-02-25', '2021-08-31', '2025-08-28']:
    tt = pd.Timestamp(t)
    if tt in nav.index:
        print(f'  {t}: nav {nav[tt]:.4f} (1x {nav0[tt]:.4f})')
print('\n最大/最小敞口', ex.max(), ex.min(), '负 nav 天数', int((nav <= 0).sum()))
