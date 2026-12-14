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
print('nav0 end', nav0.iloc[-1], 'held days', int(held.sum()), 'trades', len(tr), 'idx n', len(px))
print('compound of trade rets', np.prod(1 + tr['ret'].values))
print('sum of ret', tr['ret'].sum())
print(tr[['entry_date', 'exit_date', 'ret']].head(8).to_string())
nav, ex, blow, ratio = simulate(px, tr, set(), 1.0, 0.05)
print('sim end', nav.iloc[-1], 'expo days', int((ex > 0).sum()))
# 检查 W 的持仓天数
idx = px.index
W = np.zeros(len(idx))
for _, r in tr.iterrows():
    a = idx.get_loc(pd.Timestamp(r['entry_date'])); b = idx.get_loc(pd.Timestamp(r['exit_date']))
    W[a:b] = 1.0
print('W days', int(W.sum()), 'overlap?', int((np.cumsum(W) > 1).sum()))
d = pd.DataFrame({'nav0': nav0, 'nav_sim': nav, 'held': held.astype(int), 'W': W})
d['diff'] = d['nav_sim'] - d['nav0']
print(d.iloc[[0, 5, 10, 50, 100, 200, 500, 1000, 1500, 2000, -1]].round(4).to_string())
print('\n持有但W=0 的天数:', int(((held.astype(int) == 1) & (W == 0)).sum()))
print('W=1但未持有 的天数:', int(((W == 1) & (held.astype(int) == 0)).sum()))
