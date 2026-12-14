# -*- coding: utf-8 -*-
"""floor2d_year.py：分年对照 + 被剔除交易的成色。"""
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


def yearly(nav, held):
    n = nav.dropna()
    out = {}
    for y, g in n.groupby(n.index.year):
        base = n[n.index < pd.Timestamp(f'{y}-01-01')]
        b0 = base.iloc[-1] if len(base) else 1.0
        out[y] = (g.iloc[-1] / b0 - 1) * 100
    return out


for name, lab in [('etf512100_qfq', '中证1000'), ('idx2000', '中证2000')]:
    px = B.load_px(name)
    base = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=True,
                x_same_day=True, cost_bps=2.0, start='2016-11-04', end='2026-11-30')
    n1, h1, t1 = run(px, amv, e1=4.0, e2=4.0, **base)
    n2, h2, t2 = run(px, amv, e1=4.0, e2=99.0, ent_extra=extra, **base)
    y1, y2 = yearly(n1, h1), yearly(n2, h2)
    bh = yearly(px['close'], None)
    print(f'\n=== {lab} 分年（%）：现行 OR | 两日+当日>=2% | 买入持有 ===')
    win = 0
    for y in sorted(y1):
        d = y2[y] - y1[y]
        win += d > 0
        print(f'  {y}  {y1[y]:7.2f}  {y2[y]:7.2f}  {bh.get(y, float("nan")):7.2f}   差 {d:+6.2f}pp')
    print(f'  两日+2% 跑赢 {win}/{len(y1)} 年')
    # 被剔除的交易
    drop = t1[~t1['entry_date'].isin(t2['entry_date'])]
    print(f'  被门槛剔除 {len(drop)} 笔：均值 {drop["ret"].mean()*100:+.2f}%  中位 {drop["ret"].median()*100:+.2f}%  '
          f'胜率 {(drop["ret"]>0).mean()*100:.0f}%  合计 {drop["ret"].sum()*100:+.2f}%')
    if len(drop):
        print('   明细：' + '；'.join(f'{d.date()}({r*100:+.1f}%)'
                                     for d, r in zip(drop['entry_date'], drop['ret'])))
