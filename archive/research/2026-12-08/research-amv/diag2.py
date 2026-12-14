import os
import numpy as np, pandas as pd
import backtest as B

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)

# 1) level ratio vs official over the 64-day validation window
c = pd.read_csv(os.path.join(DATA, 'validate_64d.csv'))
print(c.columns.tolist())
cols = [x for x in c.columns]
print(c.head(3).to_string())

# 2) conditional returns: index/ETF daily return when in position vs flat
px = B.load_px('etf512100_qfq')
amv = B.load_amv()
pct, entry, exit_ = B.signals(amv)
nav, held, tr = B.backtest(px, entry, exit_, start='2016-11-04')
r = px['close'].pct_change().reindex(nav.index) * 100
h = held.reindex(nav.index).fillna(False)
print('\nETF daily ret  in-pos mean %.3f%%  (n=%d)   flat mean %.3f%%  (n=%d)' %
      (r[h].mean(), h.sum(), r[~h].mean(), (~h).sum()))
for yr in range(2017, 2027):
    m = (nav.index.year == yr)
    if m.sum() < 10: continue
    print(yr, 'in %6.3f%%  flat %6.3f%%' % (r[m & h].mean(), r[m & ~h].mean()))

# 3) 2-day rolling sum distribution sanity
print('\n2d sum>4 count in-sample', int((pct + pct.shift(1) >= 4).sum()))
