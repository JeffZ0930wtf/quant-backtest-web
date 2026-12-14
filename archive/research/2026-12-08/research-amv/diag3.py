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
rng = np.random.default_rng(11)

CFG = {
    'V0 原始':        dict(use_ma=False, intraday=None, same_day=False),
    'V1 +MA13':      dict(use_ma=True, intraday=None, same_day=False),
    'V1b +MA13+1450': dict(use_ma=True, intraday=None, same_day=True),
    'V2 +dayhigh2.3': dict(use_ma=True, intraday=2.3, same_day=False),
    'V3 +peak2.3':   dict(use_ma=True, intraday=2.3, intraday_ref='pos_peak', same_day=False),
    'V4 +peak4%':    dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False),
    'V5 +peak4+1450': dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=True),
}


def yearly(nav, held):
    bh = px['close'][px.index >= S]; bh = (bh / bh.iloc[0]).reindex(nav.index).ffill()
    df = pd.DataFrame({'s': nav, 'b': bh})
    g = df.groupby(df.index.year).agg(s0=('s', 'first'), s1=('s', 'last'),
                                      b0=('b', 'first'), b1=('b', 'last'))
    g['strat'] = (g.s1 / g.s0 - 1) * 100
    g['bh'] = (g.b1 / g.b0 - 1) * 100
    return g[['strat', 'bh']]


print('--- yearly (%) ---')
tab = {}
for k, kw in CFG.items():
    nav, held, tr = run(px, amv, start=S, **kw)
    tab[k] = yearly(nav, held)['strat']
    pf = B.perf(nav, held)
    print(f'{k:16s} tot {pf["total"]*100:6.1f}% cagr {pf["cagr"]*100:5.2f}% mdd {pf["mdd"]*100:6.1f}% sharpe {pf["sharpe"]:5.2f}')
print(pd.DataFrame(tab).round(1).to_string())
print('\nbuy&hold:');  print(yearly(nav, held)['bh'].round(1).to_string())

print('\n--- overnight gap after a +4% signal day (all days, ETF) ---')
pct = amv.pct_change() * 100
gap = (px['open'] / px['close'].shift(1) - 1) * 100
sig = (pct >= 4).reindex(gap.index).fillna(False)
print('signal days n=%d  mean gap %.3f%%  median %.3f%%   all days mean gap %.3f%%' %
      (sig.sum(), gap[sig].mean(), gap[sig].median(), gap.mean()))

print('\n--- sub-periods (CAGR %) ---')
for k, kw in CFG.items():
    nav, held, tr = run(px, amv, start=S, **kw)
    a = nav[nav.index <= '2021-12-31']; b = nav[nav.index >= '2022-01-01']
    ca = (a.iloc[-1] / a.iloc[0]) ** (252 / len(a)) - 1
    cb = (b.iloc[-1] / b.iloc[0]) ** (252 / len(b)) - 1
    print(f'{k:16s} 2016-2021 {ca*100:6.2f}%   2022-2026 {cb*100:6.2f}%')

print('\n--- permutation test: roll the 0AMV return series, rebuild signals ---')
base_pct = pct.reindex(px.index[px.index >= S]).fillna(0).values
p0 = amv.iloc[0]
for k in ['V0 原始', 'V1 +MA13', 'V4 +peak4%']:
    nav, held, tr = run(px, amv, start=S, **CFG[k])
    real = nav.iloc[-1] - 1
    out = []
    for it in range(200):
        sh = int(rng.integers(60, len(base_pct) - 60))
        pc = np.roll(base_pct, sh)
        ser = pd.Series(p0 * np.cumprod(1 + pc / 100), index=px.index[px.index >= S])
        n2, h2, t2 = run(px, ser, start=S, **CFG[k])
        out.append(n2.iloc[-1] - 1)
    out = np.array(out)
    print(f'{k:16s} real {real*100:6.1f}%  shifted mean {out.mean()*100:6.1f}%  p95 {np.percentile(out,95)*100:6.1f}%  '
          f'p = {(out >= real).mean():.3f}')
