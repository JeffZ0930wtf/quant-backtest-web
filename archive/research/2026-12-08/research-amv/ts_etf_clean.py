# -*- coding: utf-8 -*-
"""ts_etf_clean.py：只在 512890 与指数跟踪良好的区间（2022-01 起）比较真实 ETF 与指数口径。"""
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run
import _research_paths as paths

amv = B.load_amv()
pct = amv.pct_change() * 100
two = pct + pct.shift(1)
f2 = (two >= 4.0) & (pct >= 2.0)
K = dict(e1=4.0, e2=99.0, ent_extra=f2, x_amv=-2.3, ma=10, use_ma=True, intraday=4.0,
         intraday_ref='pos_peak', same_day=True, x_same_day=True, cost_bps=2.0)

ts = pd.read_csv(paths.AMV_BT_DATA_DIR / 'etf512100_ts.csv', parse_dates=['date']).set_index('date')
for c in ['open', 'high', 'low', 'close']:
    ts[c] = ts[c].astype(float) * ts['adj_factor']
etf = pd.read_csv(paths.AMV_BT_DATA_DIR / 'etf512890.csv', parse_dates=['date']).set_index('date')['hfq_close']
idxd = pd.read_csv(paths.AMV_BT_DATA_DIR / 'divlow_tr.csv', parse_dates=['date']).set_index('date')['close']


def blend(nav, held, idx, rb):
    rs = pd.Series(nav, index=idx).pct_change().fillna(0).values
    hs = pd.Series(held, index=idx).values
    out = np.ones(len(idx))
    for t in range(1, len(idx)):
        if hs[t] and not hs[t - 1]:
            out[t] = out[t - 1] * (1 + rb[t]) * (1 + rs[t])
        elif hs[t]:
            out[t] = out[t - 1] * (1 + rs[t])
        elif hs[t - 1]:
            out[t] = out[t - 1] * (1 + rs[t])
        else:
            out[t] = out[t - 1] * (1 + rb[t])
    return pd.Series(out, index=idx)


st, en = '2022-01-04', '2026-11-30'
nav, held, _ = run(ts, amv, start=st, end=en, **K)
ix = ts.loc[st:en].index
re = etf.reindex(ix).ffill().pct_change().fillna(0).values
ri = idxd.reindex(ix).ffill().pct_change().fillna(0).values
for tag, nv in [('纯策略（空仓吃 0）', pd.Series(nav, index=ix)),
                ('空仓买 512890（真ETF）', blend(nav, held, ix, re)),
                ('空仓买 H20269（指数）', blend(nav, held, ix, ri))]:
    p = B.perf(nv, pd.Series(np.ones(len(ix)), index=ix) > 0)
    print(f'{tag:22s} 总 {(nv.iloc[-1] - 1) * 100:7.1f}%  年化 {p["cagr"] * 100:5.2f}%  '
          f'回撤 {p["mdd"] * 100:6.2f}%  SR {p["sharpe"]:.2f}  Calmar {p["cagr"] / abs(p["mdd"]):.2f}')
print(f'空仓占比 {(1 - np.mean(held)) * 100:.1f}%   区间年化：512890 {((np.prod(1 + re)) ** (240 / len(ix)) - 1) * 100:.2f}%  '
      f'H20269 {((np.prod(1 + ri)) ** (240 / len(ix)) - 1) * 100:.2f}%')
