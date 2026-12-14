# -*- coding: utf-8 -*-
"""macd_filter.py：MACD 状态当「入场过滤器」有没有用。"""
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


def macd(s, fast=12, slow=26, sig=9):
    dif = s.ewm(span=fast, adjust=False).mean() - s.ewm(span=slow, adjust=False).mean()
    dea = dif.ewm(span=sig, adjust=False).mean()
    return dif, dea


dif, dea = macd(amv)
up = dif > dea

for name, lab in [('etf510500', '中证500'), ('etf512100_qfq', '中证1000'), ('idx2000', '中证2000')]:
    px = B.load_px(name)
    for st, en, pn in [('2016-11-04', '2026-11-30', '10年'), ('2021-12-01', '2026-11-30', '近5年')]:
        out = []
        for tag, ent in [('基准', f2), ('只在水上', f2 & up), ('只在水下', f2 & ~up)]:
            nav, held, tr = run(px, amv, e1=4.0, e2=99.0, ent_extra=ent, x_amv=-2.3, ma=10,
                                use_ma=True, intraday=4.0, intraday_ref='pos_peak',
                                same_day=True, x_same_day=True, cost_bps=2.0, start=st, end=en)
            p = B.perf(pd.Series(nav), held > 0)
            out.append(f'{tag} {p["cagr"]*100:5.2f}/{p["mdd"]*100:6.2f}/{p["sharpe"]:.2f}/{len(tr):3d}笔')
        print(lab, pn, ' | '.join(out))
