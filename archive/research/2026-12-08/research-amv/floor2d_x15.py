# -*- coding: utf-8 -*-
"""floor2d_x15.py：把「两日+当日门槛」的最好配置做 1x / 1.5x 对照。"""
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
extra = (two >= 4.0) & (pct >= 2.0)

CFG = [('现行 OR（单日或两日）', dict(e1=4.0, e2=4.0)),
       ('仅单日', dict(e1=4.0, e2=99.0)),
       ('两日+当日>=2%', dict(e1=4.0, e2=99.0, ent_extra=extra))]

rows = []
for name, lab in [('etf512100_qfq', '中证1000'), ('idx2000', '中证2000')]:
    px = B.load_px(name)
    for st, en, pn in [('2016-11-04', '2026-11-30', '全期'), ('2021-12-01', '2026-11-30', '近5年')]:
        base = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=True,
                    x_same_day=True, cost_bps=2.0, start=st, end=en)
        px_sub = px.loc[pd.Timestamp(st):pd.Timestamp(en)]
        for tag, kw in CFG:
            nav, held, tr = run(px, amv, **base, **kw)
            out = dict(标的=lab, 期间=pn, 口径=tag, 笔数=len(tr))
            for L in (1.0, 1.5):
                n, e, _, _ = simulate(px_sub, tr, L=L)
                p = B.perf(n, e)
                out[f'cagr{L}'] = p['cagr'] * 100
                out[f'mdd{L}'] = p['mdd'] * 100
                out[f'sr{L}'] = p['sharpe']
            rows.append(out)

df = pd.DataFrame(rows)
print(df.to_string(index=False, float_format=lambda v: f'{v:7.2f}'))
df.to_csv(os.path.join(DATA, 'floor2d_x15.csv'), index=False, encoding='utf-8-sig')
