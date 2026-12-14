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
nav0, held0, tr0 = run(px, amv, use_ma=False, intraday=None, same_day=False, start=S)
print('columns:', list(tr0.columns))
print(tr0.head(3).to_string())
nav2, held2, tr2 = run(px, amv, use_ma=True, intraday=None, same_day=True, start=S)
print('\nV1b head:'); print(tr2.head(3).to_string())

# 判定 entry_date 是交易日还是信号日
r = tr0.iloc[0]; ed = pd.Timestamp(r['entry_date']); i = px.index.get_loc(ed)
print('\nfirst trade entry_date', ed.date(), 'px', r['entry_px'])
print('open[d]=%.4f  open[d+1]=%.4f  close[d]=%.4f  close[d-1]=%.4f' %
      (px['open'].iloc[i], px['open'].iloc[i + 1], px['close'].iloc[i], px['close'].iloc[i - 1]))
