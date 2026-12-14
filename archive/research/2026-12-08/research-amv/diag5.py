import os
import numpy as np, pandas as pd
import backtest as B

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
amv = B.load_amv()
px = B.load_px('etf512100_qfq')
pct = amv.pct_change() * 100
gap = (px['open'] / px['close'].shift(1) - 1) * 100
sig = (pct >= 4).reindex(gap.index).fillna(False)
g = gap[sig].sort_values(ascending=False)
print('signal days with ETF data:', sig.sum())
print('top 8 gaps on signal days:')
print(g.head(8).round(2).to_string())
print('\nmean %.3f  mean excl. 2024-10-08 %.3f  median %.3f' %
      (g.mean(), g.drop(pd.Timestamp('2024-10-08'), errors='ignore').mean(), g.median()))
print('\nlowest 5:'); print(g.tail(5).round(2).to_string())
