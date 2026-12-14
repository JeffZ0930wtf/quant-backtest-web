# -*- coding: utf-8 -*-
"""ma_sweep2.py：均线止损 MA8~MA13 逐档，当前最优配置（两日+2% 入场 / 峰值4% / 0AMV-2.3% 于 14:30）。"""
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
f2 = (two >= 4.0) & (pct >= 2.0)

CASES = [('etf510500', '中证500'), ('etf512100_qfq', '中证1000'), ('idx2000', '中证2000')]
PERIODS = [('2016-11-04', '2026-11-30', '10年'), ('2021-12-01', '2026-11-30', '近5年')]
MAS = [8, 9, 10, 11, 12, 13]

rows = []
for name, lab in CASES:
    px = B.load_px(name)
    for st, en, pn in PERIODS:
        for ma in MAS:
            nav, held, tr = run(px, amv, e1=4.0, e2=99.0, ent_extra=f2, x_amv=-2.3, ma=ma,
                                use_ma=True, intraday=4.0, intraday_ref='pos_peak',
                                same_day=True, x_same_day=True, cost_bps=2.0, start=st, end=en)
            p = B.perf(pd.Series(nav), held > 0)
            wy = tr['exit_why'].astype(str)
            n_ma = int(wy.str.startswith('ma').sum())
            n_pk = int(wy.str.startswith('intra').sum())
            rows.append(dict(标的=lab, 期间=pn, MA=ma, 年化=p['cagr'] * 100, 回撤=p['mdd'] * 100,
                             SR=p['sharpe'], Calmar=p['cagr'] / abs(p['mdd']), 笔数=len(tr),
                             仓位=p['exposure'], 均线出场=n_ma, 峰值出场=n_pk,
                             单笔=tr['ret'].mean() * 100 if len(tr) else np.nan))

df = pd.DataFrame(rows)
for pn in ['10年', '近5年']:
    print(f'\n===== {pn} =====')
    print(df[df['期间'] == pn].drop(columns=['期间']).to_string(index=False, float_format=lambda v: f'{v:6.2f}'))
df.to_csv(os.path.join(DATA, 'ma_sweep2.csv'), index=False, encoding='utf-8-sig')
