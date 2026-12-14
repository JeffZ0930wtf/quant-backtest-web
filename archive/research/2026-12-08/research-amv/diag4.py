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
pct = amv.pct_change() * 100

nav0, held0, tr0 = run(px, amv, use_ma=False, intraday=None, same_day=False, start=S)
nav1, held1, tr1 = run(px, amv, use_ma=True, intraday=None, same_day=False, start=S)

print('--- entry gap: close(signal day) -> open(entry day), actual entries ---')
gaps = []
for _, r in tr0.iterrows():
    e = pd.Timestamp(r['entry_date'])
    i = px.index.get_loc(e)
    if i == 0:
        continue
    gaps.append(px['open'].iloc[i] / px['close'].iloc[i - 1] - 1)
gaps = np.array(gaps)
print('V0 entries n=%d  mean gap %+.3f%%  median %+.3f%%  share positive %.0f%%' %
      (len(gaps), gaps.mean() * 100, np.median(gaps) * 100, 100 * (gaps > 0).mean()))

print('\n--- close vs next open on the same days (what the 14:50 rule buys) ---')
print('cost of waiting one night, per entry: %+.3f%%' % (gaps.mean() * 100))

print('\n--- why so little difference? entry price comparison V0 vs V1b ---')
nav2, held2, tr2 = run(px, amv, use_ma=True, intraday=None, same_day=True, start=S)
m1 = tr1.set_index('entry_date')['entry_px']
m2 = tr2.set_index('entry_date')['entry_px']
common = m1.index.intersection(m2.index)
print('common entries', len(common))
if len(common):
    diff = (m2[common] / m1[common] - 1) * 100
    print('14:50 price vs next open: mean %+.3f%%  median %+.3f%%' % (diff.mean(), diff.median()))

print('\n--- exit reason share and holding days ---')
for tag, tr in [('V0', tr0), ('V1 MA13', tr1), ('V1b +1450', tr2)]:
    d = (pd.to_datetime(tr['exit_date']) - pd.to_datetime(tr['entry_date'])).dt.days
    print(tag, 'n', len(tr), 'avg days %.1f' % d.mean(), tr['exit_why'].value_counts().to_dict())

print('\n--- how many entries are in the 4.0-4.3% band (14:50 proxy risk) ---')
e_band = 0
for _, r in tr2.iterrows():
    i = amv.index.get_loc(pd.Timestamp(r['entry_date']))
    v = pct.iloc[i]
    if 4.0 <= v < 4.3:
        e_band += 1
print('entries with close-pct in [4.0,4.3): %d of %d' % (e_band, len(tr2)))

print('\n--- conservative same-day filter: require close-pct >= 4.3% instead of 4.0% ---')
for th in [4.0, 4.3, 4.6]:
    n3, h3, t3 = run(px, amv, use_ma=True, intraday=None, same_day=True, e1=th, start=S)
    pf = B.perf(n3, h3)
    print('same-day thr %.1f%%  cagr %5.2f%%  mdd %6.1f%%  n %d' % (th, pf['cagr'] * 100, pf['mdd'] * 100, len(t3)))
