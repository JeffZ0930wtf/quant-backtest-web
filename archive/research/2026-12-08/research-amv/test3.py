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
V1 = dict(use_ma=True, intraday=None, same_day=False)


def row(tag, kw, show_year=True):
    nav, held, tr = run(px, amv, start=S, **kw)
    pf = B.perf(nav, held)
    yr = nav.index.year
    extra = ''
    if show_year:
        parts = []
        for y in [2019, 2021, 2025]:
            m = yr == y; s = nav[m]; c0 = nav[nav.index < s.index[0]]
            parts.append(f'{y} {((s.iloc[-1]/c0.iloc[-1])-1)*100:+5.1f}')
        extra = '  ' + ' '.join(parts)
    why = tr['exit_why'].value_counts().to_dict() if len(tr) else {}
    print(f'{tag:26s} cagr {pf["cagr"]*100:6.2f}%  mdd {pf["mdd"]*100:6.1f}%  sharpe {pf["sharpe"]:5.2f}  '
          f'expo {pf["exposure"]*100:4.0f}%  n {len(tr):3d}  win {(tr["ret"]>0).mean()*100 if len(tr) else 0:4.0f}%{extra}  {why}')
    return pf


print('=== 基准 ===')
row('V4 基准(1日/2日)', V4)
row('V1 仅MA13', V1)

print('\n=== 1) 入场放宽到 3 日累计 >=4% ===')
row('V4 +3日', dict(V4, use3=True))
row('V1 +3日', dict(V1, use3=True))
row('V4 仅3日(去1/2日)', dict(V4, use3=True, e1=99, e2=99))

print('\n=== 2) 买入后亏本就卖 ===')
row('V4 +保本(盘中)', dict(V4, breakeven='intraday'))
row('V4 +保本(收盘确认)', dict(V4, breakeven='eod'))
row('V4 +3日 +保本(收盘)', dict(V4, use3=True, breakeven='eod'))

print('\n=== 3) 止损幅度随入场强度变化 (k>0 越强越松, k<0 越强越紧) ===')
for k in [-1.5, -1.0, -0.5, 0.0, 0.5, 0.75, 1.0, 1.5]:
    row(f'V4 dyn_k={k:+.2f}', dict(V4, dyn_k=k))
print()
for k in [-1.0, 0.0, 0.5, 1.0]:
    row(f'V4+3日 dyn_k={k:+.2f}', dict(V4, use3=True, dyn_k=k))

print('\n=== 组合最优尝试 ===')
row('V4+3日+dyn_k=1.0', dict(V4, use3=True, dyn_k=1.0))
row('V4+3日+dyn_k=1.0+保本', dict(V4, use3=True, dyn_k=1.0, breakeven='eod'))
row('V4+3日+dyn_k=1.0+1450', dict(V4, use3=True, dyn_k=1.0, same_day=True))
