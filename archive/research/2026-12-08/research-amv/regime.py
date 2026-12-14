# -*- coding: utf-8 -*-
"""regime.py：按「单边牛 / 单边熊 / 震荡」拆分，看策略在三种环境里的日度表现。

环境定义（因果、不用未来数据）：标的自身 trailing 60 日涨跌幅
    单边牛 r60 >= +10%；单边熊 r60 <= -10%；其余为震荡。
"""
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
extra = (two >= 4.0) & (pct >= 2.0)

CFG = [('现行', dict(e1=4.0, e2=4.0)),
       ('仅单日', dict(e1=4.0, e2=99.0)),
       ('两日+2%', dict(e1=4.0, e2=99.0, ent_extra=extra))]

CASES = [('etf510500', '中证500ETF'), ('etf512100_qfq', '中证1000ETF'), ('idx2000', '中证2000指数')]
PERIODS = [('2016-11-04', '2026-11-30', '10年'), ('2021-12-01', '2026-11-30', '近5年')]


def label(px, thr=10.0):
    r60 = px['close'].pct_change(60)
    lab = pd.Series('震荡', index=px.index)
    lab[r60 >= thr / 100] = '单边牛'
    lab[r60 <= -thr / 100] = '单边熊'
    return lab


rows = []
for name, lab_name in CASES:
    px = B.load_px(name)
    r_idx = px['close'].pct_change()
    for st, en, pn in PERIODS:
        lab = label(px).reindex(px.index)
        base = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=True,
                    x_same_day=True, cost_bps=2.0, start=st, end=en)
        for tag, kw in CFG:
            nav, held, tr = run(px, amv, **base, **kw)
            s = pd.Series(nav, index=px.index).pct_change()
            sub = (s.index >= pd.Timestamp(st)) & (s.index <= pd.Timestamp(en))
            s, h, ri, lg = s[sub], pd.Series(held, index=px.index)[sub], r_idx[sub], lab[sub]
            for g in ['单边牛', '单边熊', '震荡']:
                m = lg == g
                if m.sum() == 0:
                    continue
                rows.append(dict(标的=lab_name, 期间=pn, 口径=tag, 环境=g, 天数=int(m.sum()),
                                 占比=m.mean() * 100, 策略日均bp=s[m].mean() * 1e4,
                                 指数日均bp=ri[m].mean() * 1e4,
                                 差额bp=(s[m].mean() - ri[m].mean()) * 1e4,
                                 策略年化=(1 + s[m].mean()) ** 244 - 1,
                                 持仓=h[m].mean() * 100))

df = pd.DataFrame(rows)
df['策略年化'] = df['策略年化'] * 100
for pn in ['10年', '近5年']:
    print(f'\n===== {pn} =====')
    sub = df[df['期间'] == pn].drop(columns=['期间'])
    print(sub.to_string(index=False, float_format=lambda v: f'{v:8.2f}'))
df.to_csv(os.path.join(DATA, 'regime.csv'), index=False, encoding='utf-8-sig')
