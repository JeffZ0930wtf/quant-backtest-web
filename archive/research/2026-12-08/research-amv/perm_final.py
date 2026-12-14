# -*- coding: utf-8 -*-
"""perm_final.py：终版策略的置换检验（滚动 0AMV 收益序列，200 次）。"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
rng = np.random.default_rng(20261130)
amv = B.load_amv()
pct = amv.pct_change() * 100.0
N = 200
shifts = rng.integers(60, len(amv) - 60, N)

ST, EN = '2016-11-04', '2026-11-30'


def make(pv):
    a = amv.iloc[0] * np.cumprod(1 + pv.values / 100.0)
    return pd.Series(a, index=amv.index)


def cfg(a):
    p = a.pct_change() * 100
    two = p + p.shift(1)
    return dict(e1=4.0, e2=99.0, ent_extra=(two >= 4.0) & (p >= 2.0), x_amv=-2.3, ma=10,
                use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=True,
                x_same_day=True, cost_bps=2.0, start=ST, end=EN)


for name, lab in [('etf510500', '中证500ETF'), ('etf512100_qfq', '中证1000ETF'), ('idx2000', '中证2000指数')]:
    px = B.load_px(name)
    nav, held, tr = run(px, amv, **cfg(amv))
    real = (np.asarray(nav)[-1] - 1) * 100
    res = []
    for k in shifts:
        a = make(pd.Series(np.roll(pct.values, k), index=amv.index))
        n2, _, _ = run(px, a, **cfg(a))
        res.append((np.asarray(n2)[-1] - 1) * 100)
    res = np.array(res)
    p = (res >= real).mean()
    print(f'{lab}: 实际 {real:7.1f}%  平移均值 {res.mean():6.1f}%  中位 {np.median(res):6.1f}%  '
          f'p95 {np.percentile(res, 95):6.1f}%  p 值 {p:.3f}')
