import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run
from lever import macd_events

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
amv = B.load_amv()
px = B.load_px('etf512100_qfq')
nav0, held, tr = run(px, amv, use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False, start='2016-11-04')
up, water, ph = macd_events(amv)
trig = sorted(set(up[up & water].index))
print('水上任意金叉日期与所在交易:')
for d in trig:
    row = tr[(tr['entry_date'] <= d) & (tr['exit_date'] > d)]
    if len(row) == 0:
        print(f'  {d.date()}  —— 空仓，忽略')
        continue
    r = row.iloc[0]
    print(f'  {d.date()}  在交易中 entry {r["entry_date"].date()} exit {r["exit_date"].date()} ret {r["ret"]*100:+.2f}%')

print('\n前 10 笔交易:')
print(tr.head(10)[['entry_date', 'exit_date', 'entry_px', 'exit_px', 'ret', 'exit_why']].to_string())
