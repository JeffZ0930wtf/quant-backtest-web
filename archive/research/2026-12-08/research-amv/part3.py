# -*- coding: utf-8 -*-
"""part3.py：分仓规则 —— 原版（只查次日）、3 日窗口、每日检查三种口径。"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest3 import run as run3

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
amv = B.load_amv()
pct = amv.pct_change() * 100.0
two = pct + pct.shift(1)
f2 = (two >= 4.0) & (pct >= 2.0)

CASES = [('etf510500', '中证500'), ('etf512100_qfq', '中证1000'), ('idx2000', '中证2000')]
PERIODS = [('2016-11-04', '2026-11-30', '10年'), ('2021-12-01', '2026-11-30', '近5年')]

CFG = [('基准（不分仓）', dict(check_pos=0)),
       ('只查次日', dict(check_pos=1, check_window=1)),
       ('3 日窗口', dict(check_pos=1, check_window=3)),
       ('每日检查', dict(check_pos=1, check_mode='daily'))]

rows = []
for name, lab in CASES:
    px = B.load_px(name)
    for st, en, pn in PERIODS:
        b = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=True,
                 x_same_day=True, cost_bps=2.0, start=st, end=en)
        ent = dict(e1=4.0, e2=99.0, ent_extra=f2)
        for tag, kw in CFG:
            nav, w, tr = run3(px, amv, **b, **ent, **kw)
            p = B.perf(pd.Series(nav), w > 0)
            rows.append(dict(标的=lab, 期间=pn, 配置=tag, 年化=p['cagr'] * 100, 回撤=p['mdd'] * 100,
                             SR=p['sharpe'], Calmar=p['cagr'] / abs(p['mdd']), 笔数=len(tr),
                             平均仓位=w.mean() * 100,
                             减仓次数=int(tr['cut'].sum()) if 'cut' in tr else 0,
                             单笔=tr['ret'].mean() * 100 if len(tr) else np.nan))

df = pd.DataFrame(rows)
for pn in ['10年', '近5年']:
    print(f'\n===== {pn}（入场口径：两日+2%） =====')
    print(df[df['期间'] == pn].drop(columns=['期间']).to_string(index=False, float_format=lambda v: f'{v:7.2f}'))
df.to_csv(os.path.join(DATA, 'part3.csv'), index=False, encoding='utf-8-sig')
