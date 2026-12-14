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
out = []
for t in range(n):
    w = W[t]
    E_open = cash + sh * o[t]
    cur_w = (sh * o[t]) / E_open if E_open > 1e-12 else 0.0
    if abs(cur_w - w) > 1e-9:
        tgt = w * E_open
        dsh = tgt / o[t] - sh
        sh += dsh
        cash -= dsh * o[t] + abs(dsh) * o[t] * cost
    debt = max(0.0, -cash)
    cash -= debt * rate / 252.0
    out.append(cash + sh * c[t])
sim = np.array(out)
diff = np.abs(sim - nav0.values)
k = int(np.argmax(diff > 1e-6))
print('first divergence at', idx[k], 'sim', sim[k], 'nav0', nav0.values[k], 'prev', idx[k - 1], sim[k - 1], nav0.values[k - 1])
print('W around:', W[k - 3:k + 3], 'held:', held.values[k - 3:k + 3])
print(tr[(tr['entry_date'] <= idx[k]) & (tr['exit_date'] >= idx[k - 5])][['entry_date', 'exit_date', 'ret', 'exit_why']].to_string())
print('\nW days', int(W.sum()), 'held days', int(held.sum()))
print('mismatch days (W!=held):', int((W != held.values.astype(float)).sum()))
bad = np.where(W != held.values.astype(float))[0]
print('first mismatches', [(str(idx[i].date()), W[i], int(held.values[i])) for i in bad[:10]])
