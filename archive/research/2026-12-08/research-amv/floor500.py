# -*- coding: utf-8 -*-
"""floor500.py：把「两日累计 + 当日门槛」搬到中证500，并与 1000/2000 并排。"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
amv = B.load_amv()
pct = amv.pct_change() * 100.0
two = pct + pct.shift(1)

CASES = [('etf510500', '中证500ETF'), ('etf512100_qfq', '中证1000ETF'), ('idx2000', '中证2000指数')]
PERIODS = [('2016-11-04', '2026-11-30', '10年'), ('2021-12-01', '2026-11-30', '近5年')]
FLOORS = [1.5, 2.0, 2.5, 3.0]

rows = []
for name, lab in CASES:
    px = B.load_px(name)
    for st, en, pn in PERIODS:
        base = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=True,
                    x_same_day=True, cost_bps=2.0, start=st, end=en)
        cfgs = [('现行', dict(e1=4.0, e2=4.0)), ('仅单日', dict(e1=4.0, e2=99.0))]
        for f in FLOORS:
            cfgs.append((f'两日+{f:g}%', dict(e1=4.0, e2=99.0, ent_extra=(two >= 4.0) & (pct >= f))))
        for tag, kw in cfgs:
            nav, held, tr = run(px, amv, **base, **kw)
            p = B.perf(nav, held)
            rows.append(dict(标的=lab, 期间=pn, 口径=tag, 年化=p['cagr'] * 100, 回撤=p['mdd'] * 100,
                             SR=p['sharpe'], Calmar=p['cagr'] / abs(p['mdd']), 笔数=len(tr),
                             持仓=held.mean() * 100, 单笔=tr['ret'].mean() * 100,
                             胜率=(tr['ret'] > 0).mean() * 100))

df = pd.DataFrame(rows)
for pn in ['10年', '近5年']:
    print(f'\n===== {pn} =====')
    sub = df[df['期间'] == pn].drop(columns=['期间'])
    print(sub.to_string(index=False, float_format=lambda v: f'{v:7.2f}'))
df.to_csv(os.path.join(DATA, 'floor500.csv'), index=False, encoding='utf-8-sig')
