import os, json
import numpy as np, pandas as pd
import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
import backtest as B

amv = B.load_amv()
pct, entry, exit_ = B.signals(amv)

px = B.load_px('etf512100_qfq')
nav, held, tr = B.backtest(px, entry, exit_, start='2016-11-04')
bh = px['close'][px.index >= '2016-11-04']; bh = bh / bh.iloc[0]
df = pd.DataFrame({'strat': nav, 'bh': bh}).dropna()
df['year'] = df.index.year
yr = df.groupby('year').agg(s0=('strat', 'first'), s1=('strat', 'last'),
                            b0=('bh', 'first'), b1=('bh', 'last'))
yr['strat_ret'] = yr.s1 / yr.s0 - 1
yr['bh_ret'] = yr.b1 / yr.b0 - 1
yr['exposure'] = held.groupby(held.index.year).mean()
print('=== yearly (ETF 512100 qfq) ===')
print((yr[['strat_ret', 'bh_ret', 'exposure']] * 100).round(1).to_string())

dd = nav / nav.cummax() - 1
print('\n=== worst drawdowns ===')
tmp = dd.copy()
out = []
while tmp.min() < -0.05 and len(out) < 6:
    end = tmp.idxmin(); peak = nav[:end].idxmax()
    out.append((str(peak.date()), str(nav[:end].idxmax().date()), str(end.date()), round(tmp.min() * 100, 1)))
    tmp = tmp[:peak] if len(tmp[:peak]) else tmp.iloc[0:0]
    tmp[:peak] = 0
for o in out:
    print(' peak', o[0], '-> trough', o[2], 'dd', o[3], '%')

print('\n=== trades by year ===')
tr2 = tr.copy()
if 'ret' not in tr2.columns:
    tr2['ret'] = tr2['exit_px'] / tr2['entry_px'] - 1
tr2['entry_year'] = pd.to_datetime(tr2['entry_date']).dt.year
g = tr2.groupby('entry_year').agg(n=('ret', 'size'), win=('ret', lambda s: (s > 0).mean()),
                                  avg=('ret', 'mean'), sum=('ret', 'sum'))
print((g.assign(win=g.win * 100, avg=g.avg * 100, sum=g['sum'] * 100)).round(1).to_string())

print('\n=== worst 8 trades ===')
print(tr2.nsmallest(8, 'ret')[['entry_date', 'entry_px', 'exit_date', 'exit_px', 'ret']]
      .assign(ret=lambda d: (d.ret * 100).round(2)).to_string(index=False))
print('\n=== best 8 trades ===')
print(tr2.nlargest(8, 'ret')[['entry_date', 'entry_px', 'exit_date', 'exit_px', 'ret']]
      .assign(ret=lambda d: (d.ret * 100).round(2)).to_string(index=False))

# signal stats
p = pct.reindex(px.index)
print('\n0AMV daily pct: mean %.2f%% sd %.2f%% min %.2f%% max %.2f%%' % (p.mean(), p.std(), p.min(), p.max()))
print('days 1d>=4: %d  2d>=4: %d  <=-2.3: %d' % ((p >= 4).sum(), ((p + p.shift(1)) >= 4).sum(), (p <= -2.3).sum()))

yr.to_csv(os.path.join(DATA, 'yearly_etf.csv'), encoding='utf-8-sig')
tr2.to_csv(os.path.join(DATA, 'trades_etf_full.csv'), index=False, encoding='utf-8-sig')
