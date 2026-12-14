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

pct = amv.pct_change() * 100
p2 = pct + pct.shift(1)
p3 = pct + pct.shift(1) + pct.shift(2)

nav, held, tr = run(px, amv, start=S, **V4)
print('=== 入场强度 vs 后续表现（V4 基准 85 笔）===')
tr = tr.copy()
tr['str'] = pd.to_numeric(tr['str'], errors='coerce')
for _, r in tr.iterrows():
    e = pd.Timestamp(r['entry_date']); i = px.index.get_loc(e)
    gi = amv.index.get_indexer([e])[0]
    tr.loc[_, 'sig_p'] = pct.iloc[gi - 1] if gi > 0 else np.nan
    tr.loc[_, 'sig_p2'] = p2.iloc[gi - 1] if gi > 0 else np.nan
    tr.loc[_, 'sig_p3'] = p3.iloc[gi - 1] if gi > 0 else np.nan
    j = px.index.get_loc(pd.Timestamp(r['exit_date']))
    lows = px['low'].iloc[i:j + 1]
    highs = px['high'].iloc[i:j + 1]
    tr.loc[_, 'mae'] = (lows.min() / r['entry_px'] - 1) * 100
    tr.loc[_, 'mfe'] = (highs.max() / r['entry_px'] - 1) * 100
    tr.loc[_, 'fwd20'] = ((px['close'].iloc[min(j + 20, len(px) - 1)] / r['entry_px'] - 1) * 100)

print(tr[['str', 'mae', 'mfe', 'ret', 'fwd20']].corr().round(3).to_string())
q = pd.qcut(tr['str'], 4, duplicates='drop')
g = tr.groupby(q, observed=True).agg(n=('ret', 'size'), str=('str', 'mean'), mae=('mae', 'mean'),
                                     mfe=('mfe', 'mean'), ret=('ret', lambda x: x.mean() * 100),
                                     win=('ret', lambda x: (x > 0).mean() * 100), fwd20=('fwd20', 'mean'))
print('\n按入场强度四分位：')
print(g.round(2).to_string())

print('\n=== 3 日窗口多出来的那批交易，质量如何 ===')
nav3, held3, tr3 = run(px, amv, start=S, use3=True, **V4)
rows = []
for _, r in tr3.iterrows():
    e = pd.Timestamp(r['entry_date'])
    gi = amv.index.get_indexer([e])[0]
    if gi <= 2:
        continue
    s1, s2, s3 = pct.iloc[gi - 1], p2.iloc[gi - 1], p3.iloc[gi - 1]
    kind = '1日' if s1 >= 4 else ('2日' if s2 >= 4 else '3日')
    rows.append(dict(kind=kind, ret=r['ret'] * 100, why=r['exit_why']))
d = pd.DataFrame(rows)
g2 = d.groupby('kind').agg(n=('ret', 'size'), avg=('ret', 'mean'), med=('ret', 'median'),
                           win=('ret', lambda x: (x > 0).mean() * 100), tot=('ret', 'sum'))
print(g2.round(2).to_string())
