# -*- coding: utf-8 -*-
"""final_spec.py：终版策略的完整业绩（供说明书使用）。"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run
from lever5 import simulate

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
amv = B.load_amv()
pct = amv.pct_change() * 100.0
two = pct + pct.shift(1)
f2 = (two >= 4.0) & (pct >= 2.0)

K = dict(e1=4.0, e2=99.0, ent_extra=f2, x_amv=-2.3, ma=10, use_ma=True, intraday=4.0,
         intraday_ref='pos_peak', same_day=True, x_same_day=True, cost_bps=2.0)

CASES = [('etf510500', '中证500ETF', '2016-11-04'), ('etf512100_qfq', '中证1000ETF', '2016-11-04'),
         ('idx2000', '中证2000指数', '2016-11-04')]
END = '2026-11-30'

for name, lab, st in CASES:
    px = B.load_px(name)
    nav, held, tr = run(px, amv, start=st, end=END, **K)
    nav = pd.Series(nav, index=px.loc[st:END].index)
    p = B.perf(nav, held > 0)
    ret = nav.pct_change().dropna()
    print(f'\n=== {lab}  {nav.index[0].date()} ~ {nav.index[-1].date()} ===')
    print(f'  总收益 {(nav.iloc[-1]-1)*100:7.1f}%   年化 {p["cagr"]*100:5.2f}%   最大回撤 {p["mdd"]*100:6.2f}%')
    print(f'  Sharpe {p["sharpe"]:.2f}  Sortino {p["sortino"]:.2f}  Calmar {p["cagr"]/abs(p["mdd"]):.2f}  年化波动 {p["vol"]*100:.1f}%')
    print(f'  持仓占比 {p["exposure"]*100:.1f}%   笔数 {len(tr)}   胜率 {(tr["ret"]>0).mean()*100:.0f}%   '
          f'单笔均值 {tr["ret"].mean()*100:+.2f}%  中位 {tr["ret"].median()*100:+.2f}%')
    print(f'  最好 {tr["ret"].max()*100:+.2f}%   最差 {tr["ret"].min()*100:+.2f}%   '
          f'平均持有 {((tr["exit_date"]-tr["entry_date"]).dt.days).mean():.1f} 天')
    wh = tr['exit_why'].astype(str).str.replace(r'ma\d+', 'ma', regex=True).value_counts()
    print('  出场结构：' + '  '.join(f'{k}:{v}' for k, v in wh.items()))
    yr = nav.groupby(nav.index.year).last() / nav.groupby(nav.index.year).last().shift(1) - 1
    yr.iloc[0] = nav.iloc[-1] / 1.0 - 1 if False else nav[nav.index.year == nav.index.year[0]].iloc[-1] - 1
    print('  分年：' + '  '.join(f'{y}:{v*100:+.1f}%' for y, v in yr.items() if not pd.isna(v)))
    bh = px['close'].loc[st:END]
    bh_y = bh.groupby(bh.index.year).last().pct_change()
    print('  买入持有分年：' + '  '.join(f'{y}:{v*100:+.1f}%' for y, v in bh_y.items() if not pd.isna(v)))
    dd = nav / nav.cummax() - 1
    i = dd.idxmin()
    j = nav.loc[:i].idxmax()
    print(f'  最大回撤段 {j.date()} → {i.date()}')

print('\n=== 1.5x 杠杆版（融资利率 5%，只在持仓期内加 0.5 倍）===')
for name, lab, st in CASES:
    px = B.load_px(name)
    nav, held, tr = run(px, amv, start=st, end=END, **K)
    n15, e15, _, _ = simulate(px.loc[st:END], tr, L=1.5, rate=0.05, cost_bps=2.0)
    p = B.perf(pd.Series(n15, index=px.loc[st:END].index), e15 > 0)
    print(f'  {lab}: 年化 {p["cagr"]*100:5.2f}%  回撤 {p["mdd"]*100:6.2f}%  Sharpe {p["sharpe"]:.2f}')
