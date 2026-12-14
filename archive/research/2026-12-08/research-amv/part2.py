# -*- coding: utf-8 -*-
"""part2.py：分仓规则（次日 0AMV<0 减 1/4、再出信号补满）在各标的上的结果。"""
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


def cfg_list(ent):
    """ent='or' 或 'floor2'。"""
    base = dict(e1=4.0, e2=4.0) if ent == 'or' else dict(e1=4.0, e2=99.0, ent_extra=f2)
    out = [('基准', dict(base, check_pos=0)),
           ('+分仓1/4（次日开盘）', dict(base, check_pos=1)),
           ('+分仓1/4（当日收盘）', dict(base, check_pos=1, check_exec='same_close')),
           ('+减到1/4', dict(base, check_pos=1, reduce_mode='to_quarter')),
           ('+每日检查减1/4', dict(base, check_pos=1, check_mode='daily'))]
    return out


rows = []
for name, lab in CASES:
    px = B.load_px(name)
    for st, en, pn in PERIODS:
        b = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=True,
                 x_same_day=True, cost_bps=2.0, start=st, end=en)
        for ent, entlab in [('or', '现行'), ('floor2', '两日+2%')]:
            for tag, kw in cfg_list(ent):
                nav, w, tr = run3(px, amv, **b, **kw)
                s = pd.Series(nav)
                p = B.perf(s, w > 0)
                cuts = int(tr['cut'].sum()) if 'cut' in tr else 0
                rows.append(dict(标的=lab, 期间=pn, 入场=entlab, 配置=tag,
                                 年化=p['cagr'] * 100, 回撤=p['mdd'] * 100, SR=p['sharpe'],
                                 Calmar=p['cagr'] / abs(p['mdd']), 笔数=len(tr),
                                 平均仓位=w.mean() * 100, 减仓次数=cuts,
                                 单笔=tr['ret'].mean() * 100 if len(tr) else np.nan))

df = pd.DataFrame(rows)
for pn in ['10年', '近5年']:
    print(f'\n===== {pn} =====')
    sub = df[df['期间'] == pn].drop(columns=['期间'])
    print(sub.to_string(index=False, float_format=lambda v: f'{v:7.2f}'))
df.to_csv(os.path.join(DATA, 'part.csv'), index=False, encoding='utf-8-sig')
