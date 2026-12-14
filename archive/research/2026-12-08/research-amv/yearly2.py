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

CFG = {
    'V0': dict(use_ma=False, intraday=None, same_day=False),
    'V1': dict(use_ma=True, intraday=None, same_day=False),
    'V4': dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False),
    'V4r': dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False, reentry_ma=True),
}
navs = {}
for k, kw in CFG.items():
    navs[k], _, _ = run(px, amv, start=S, **kw)
nav0 = list(navs.values())[0]
bh = px['close'][px.index >= pd.Timestamp(S)]
bh = (bh / bh.iloc[0]).reindex(nav0.index).ffill()
navs['BH'] = bh


def yret(s, y):
    """year return with proper year-end convention"""
    m = s.index.year == y
    end = s[m].iloc[-1]
    prev = s[s.index < s[m].index[0]]
    beg = prev.iloc[-1] if len(prev) else s[m].iloc[0]
    return (end / beg - 1) * 100


print('| 年 | V0 | V1 | V4 | V4+回补 | 买入持有 |')
print('|---|---|---|---|---|---|')
for y in range(2016, 2027):
    row = [f'{yret(navs[k], y):+.1f}' for k in ['V0', 'V1', 'V4', 'V4r', 'BH']]
    print('| %d | ' % y + ' | '.join(row) + ' |')
