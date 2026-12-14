# -*- coding: utf-8 -*-
"""part1.py：分仓规则 vs 基准。先做回归自检（check_pos=0 必须复现 V4）。"""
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

px = B.load_px('etf512100_qfq')
base = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=True,
            x_same_day=True, cost_bps=2.0, start='2016-11-04', end='2026-11-30')


def show(tag, nav, held, tr):
    nav = pd.Series(nav, index=pd.RangeIndex(len(nav)))
    p = B.perf(nav, np.asarray(held))
    ex = np.asarray(held).mean() * 100
    print(f'{tag:34s} cagr {p["cagr"]*100:6.2f}%  mdd {p["mdd"]*100:7.2f}%  SR {p["sharpe"]:5.2f}  '
          f'calmar {p["cagr"]/abs(p["mdd"]):5.2f}  笔 {len(tr):3d}  持仓 {ex:5.1f}%')
    return p


print('--- 回归自检（check_pos=0 应与 backtest2 完全一致：13.67 / -17.54 / 85 笔）---')
nav, w, tr = run3(px, amv, e1=4.0, e2=4.0, check_pos=0, **base)
show('V4 基准（单日或两日）', nav, w > 0, tr)
print('   平均仓位 %.1f%%' % (w.mean() * 100))
nav, w, tr = run3(px, amv, e1=4.0, e2=99.0, ent_extra=f2, check_pos=0, **base)
show('V4 + 两日+2% 门槛', nav, w > 0, tr)
print('   平均仓位 %.1f%%' % (w.mean() * 100))
