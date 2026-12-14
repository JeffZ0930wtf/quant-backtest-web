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

CFG = [
    ('V0 原始', dict(use_ma=False, intraday=None, same_day=False)),
    ('V1 +MA13', dict(use_ma=True, intraday=None, same_day=False)),
    ('V1b +14:50', dict(use_ma=True, intraday=None, same_day=True)),
    ('V2 +日高2.3%', dict(use_ma=True, intraday=2.3, same_day=False)),
    ('V3 +峰值2.3%', dict(use_ma=True, intraday=2.3, intraday_ref='pos_peak', same_day=False)),
    ('V4 +峰值4%', dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False)),
    ('V5 +峰值4%+14:50', dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=True)),
]
rows = []
for k, kw in CFG:
    nav, held, tr = run(px, amv, start=S, **kw)
    pf = B.perf(nav, held)
    d = (pd.to_datetime(tr['exit_date']) - pd.to_datetime(tr['entry_date'])).dt.days
    why = tr['exit_why'].value_counts().to_dict()
    rows.append(dict(cfg=k, total=pf['total'] * 100, cagr=pf['cagr'] * 100, mdd=pf['mdd'] * 100,
                     sharpe=pf['sharpe'], sortino=pf['sortino'], calmar=pf['calmar'], vol=pf['vol'] * 100,
                     expo=pf['exposure'] * 100, n=len(tr), win=(tr['ret'] > 0).mean() * 100,
                     avg=tr['ret'].mean() * 100, med=tr['ret'].median() * 100,
                     hold=d.mean(), why=why))
df = pd.DataFrame(rows)
pd.set_option('display.width', 250)
print(df.round(2).to_string(index=False))
print()
for _, r in df.iterrows():
    print(f"{r['cfg']:<18} 出场: {r['why']}")

nav, held, tr = run(px, amv, start=S, use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False)
tr = tr.sort_values('ret')
print('\nV4 最差 3 笔:')
print(tr.head(3)[['entry_date', 'exit_date', 'ret', 'exit_why']].to_string(index=False))
print('V4 最好 3 笔:')
print(tr.tail(3)[['entry_date', 'exit_date', 'ret', 'exit_why']].to_string(index=False))
