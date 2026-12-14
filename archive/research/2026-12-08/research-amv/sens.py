import os, json, itertools
import numpy as np, pandas as pd
import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
import backtest as B

amv = B.load_amv()
px = B.load_px('etf512100_qfq')
pct_all = amv.pct_change() * 100
START = '2016-11-04'


def run(thr_in=4.0, thr_out=-2.3, delay=1, cost=2.0, exit_on='amv', window=2,
        entry_arr=None, exit_arr=None):
    if entry_arr is None:
        roll = pct_all + pct_all.shift(1) if window == 2 else pct_all.rolling(window).sum()
        entry = ((pct_all >= thr_in) | (roll >= thr_in)).fillna(False)
        exit_ = (pct_all <= thr_out).fillna(False)
    else:
        entry, exit_ = entry_arr, exit_arr
    if exit_on == 'etf':
        ep = px['close'].pct_change() * 100
        exit_ = (ep <= thr_out).fillna(False)
    nav, held, tr = B.backtest(px, entry, exit_, cost_bps=cost, start=START, delay=delay)
    nav = nav.dropna()
    p = B.perf(nav, held.reindex(nav.index))
    tr2 = tr.copy()
    if len(tr2) and 'ret' not in tr2.columns:
        tr2['ret'] = tr2['exit_px'] / tr2['entry_px'] - 1
    return nav, p, tr2


print('=== baseline ===')
nav0, p0, tr0 = run()
print({k: round(float(v), 4) for k, v in p0.items()}, 'n_tr', len(tr0))
bh = px['close'][px.index >= START]; bh = bh / bh.iloc[0]

print('\n=== threshold grid: entry x exit (CAGR / MDD / trades) ===')
rows = []
for ti in [3.0, 3.5, 4.0, 4.5, 5.0]:
    for to in [-1.5, -2.0, -2.3, -3.0, -4.0]:
        _, p, tr = run(thr_in=ti, thr_out=to)
        rows.append(dict(entry=ti, exit=to, cagr=p['cagr'], mdd=p['mdd'], sharpe=p['sharpe'],
                         n=len(tr), win=(tr.ret > 0).mean() if len(tr) else np.nan))
grid = pd.DataFrame(rows)
print(grid.assign(cagr=lambda d: (d.cagr * 100).round(1), mdd=lambda d: (d.mdd * 100).round(1),
                  sharpe=lambda d: d.sharpe.round(2), win=lambda d: (d.win * 100).round(0)).to_string(index=False))
grid.to_csv(os.path.join(DATA, 'sens_grid.csv'), index=False, encoding='utf-8-sig')

print('\n=== execution / cost sensitivity (baseline params) ===')
for delay, cost, tag in [(0, 2, 'same-day close (unrealistic)'), (1, 0, 'next open, no cost'),
                         (1, 2, 'next open, 2bp'), (1, 10, 'next open, 10bp'), (2, 2, 'T+2 open')]:
    _, p, tr = run(delay=delay, cost=cost)
    print(f'{tag:32s} cagr {p["cagr"]*100:6.1f}%  mdd {p["mdd"]*100:6.1f}%  sharpe {p["sharpe"]:.2f}  n {len(tr)}')

print('\n=== exit on ETF -2.3% instead of 0AMV ===')
_, p, tr = run(exit_on='etf')
print({k: round(float(v), 4) for k, v in p.items()}, 'n_tr', len(tr))

print('\n=== 1-day-only entry (no 2-day rule) ===')
_, p, tr = run(window=1)
print({k: round(float(v), 4) for k, v in p.items()}, 'n_tr', len(tr))

print('\n=== permutation test: shift signal block by k days ===')
rng = np.random.default_rng(7)
pct_s = pct_all.copy()
roll = pct_s + pct_s.shift(1)
entry = ((pct_s >= 4.0) | (roll >= 4.0)).fillna(False).values
exit_ = (pct_s <= -2.3).fillna(False).values
base_cagr = p0['cagr']
out = []
n = len(entry)
for it in range(300):
    k = int(rng.integers(60, n - 60))
    e2 = pd.Series(np.roll(entry, k), index=pct_s.index)
    x2 = pd.Series(np.roll(exit_, k), index=pct_s.index)
    nav, held, tr = B.backtest(px, e2, x2, cost_bps=2, start=START, delay=1)
    nav = nav.dropna()
    out.append(nav.iloc[-1] / nav.iloc[0] - 1)
out = np.array(out)
print('strategy total %.1f%%   shifted mean %.1f%%  median %.1f%%  p95 %.1f%%' %
      ((nav0.iloc[-1] - 1) * 100, out.mean() * 100, np.median(out) * 100, np.percentile(out, 95) * 100))
print('p-value (share of shifts >= strategy) %.3f' % (out >= nav0.iloc[-1] - 1).mean())
