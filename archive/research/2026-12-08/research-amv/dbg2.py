import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
amv = B.load_amv()
px = B.load_px('etf512100_qfq')
nav0, held, tr = run(px, amv, use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False, start='2016-11-04')
idx = px.index
o = px['open'].values.astype(float); c = px['close'].values.astype(float)
n = len(idx)
W = np.zeros(n)
for _, r in tr.iterrows():
    a = idx.get_loc(pd.Timestamp(r['entry_date'])); b = idx.get_loc(pd.Timestamp(r['exit_date']))
    W[a:b] = 1.0
rate, cost = 0.05, 2e-4
cash, sh = 1.0, 0.0
for t in range(12):
    w = W[t]
    E_open = cash + sh * o[t]
    cur_w = (sh * o[t]) / E_open if E_open > 1e-12 else 0.0
    acted = ''
    if abs(cur_w - w) > 1e-9:
        tgt = w * E_open
        dsh = tgt / o[t] - sh
        sh += dsh
        cash -= dsh * o[t] + abs(dsh) * o[t] * cost
        acted = f'REBAL dsh={dsh:.4f}'
    debt = max(0.0, -cash)
    cash -= debt * rate / 252.0
    E = cash + sh * c[t]
    print(f'{idx[t].date()} W={w:.0f} o={o[t]:.3f} c={c[t]:.3f} Eopen={E_open:.4f} sh={sh:.4f} cash={cash:+.5f} '
          f'E={E:.5f} nav0={nav0.iloc[t]:.5f} {acted}')
