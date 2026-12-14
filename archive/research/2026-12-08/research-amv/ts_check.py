# -*- coding: utf-8 -*-
"""ts_check.py：用 tushare 数据做两件事
1) 用 tushare 复权后的 512100 重跑终版策略，与东财数据对照；
2) 空仓期改持「真实可交易的 512890 ETF」（含拆分/分红复权），对照 H20269 指数口径。
"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
amv = B.load_amv()
pct = amv.pct_change() * 100.0
two = pct + pct.shift(1)
f2 = (two >= 4.0) & (pct >= 2.0)
K = dict(e1=4.0, e2=99.0, ent_extra=f2, x_amv=-2.3, ma=10, use_ma=True, intraday=4.0,
         intraday_ref='pos_peak', same_day=True, x_same_day=True, cost_bps=2.0)


def load_ts(tag):
    d = pd.read_csv(os.path.join(DATA, tag + '.csv'), parse_dates=['date']).set_index('date')
    # 关键：tushare 的 OHLC 是不复权价，必须同乘 adj_factor，否则用开盘价成交会错得离谱
    for c in ['open', 'high', 'low', 'close']:
        d[c] = d[c].astype(float) * d['adj_factor']
    d['pct'] = d['close'].pct_change() * 100
    return d


ts1000 = load_ts('etf512100_ts')
div_etf = load_ts('etf512890')
div_idx = pd.read_csv(os.path.join(DATA, 'divlow_tr.csv'), parse_dates=['date']).set_index('date')


def blend(nav, held, idx, rb):
    nav = pd.Series(nav, index=idx)
    rs = nav.pct_change().fillna(0).values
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


def show(tag, nav, held, idx):
    p = B.perf(pd.Series(nav, index=idx), pd.Series(held, index=idx) > 0)
    print(f'{tag:26s} 总 {(pd.Series(nav, index=idx).iloc[-1]-1)*100:7.1f}%  年化 {p["cagr"]*100:5.2f}%  '
          f'回撤 {p["mdd"]*100:6.2f}%  SR {p["sharpe"]:.2f}  Calmar {p["cagr"]/abs(p["mdd"]):.2f}')
    return p


print('== 1. 同一策略，两套价格数据（512100，2016-11-04~2026-11-30）==')
px_em = B.load_px('etf512100_qfq')
n0, h0, _ = run(px_em, amv, start='2016-11-04', end='2026-11-30', **K)
show('东财前复权（报告口径）', n0, h0, px_em.loc['2016-11-04':'2026-11-30'].index)
n1, h1, _ = run(ts1000, amv, start='2016-11-04', end='2026-11-30', **K)
show('tushare 复权（复算）', n1, h1, ts1000.loc['2016-11-04':'2026-11-30'].index)

print()
print('== 2. 空仓期持红利低波：真实 ETF 512890 vs 全收益指数 H20269（2019-01-18~2026-11-30）==')
st, en = '2019-01-18', '2026-11-30'
nav, held, _ = run(ts1000, amv, start=st, end=en, **K)
idx = ts1000.loc[st:en].index
show('纯策略（空仓吃 0）', nav, held, idx)
r_etf = div_etf['hfq_close'].reindex(idx).ffill().pct_change().fillna(0.0).values
r_idx = div_idx['close'].reindex(idx).ffill().pct_change().fillna(0.0).values
show('空仓买 512890（真实ETF）', blend(nav, held, idx, r_etf), np.ones(len(idx)), idx)
show('空仓买 H20269（全收益指数）', blend(nav, held, idx, r_idx), np.ones(len(idx)), idx)
show('全程持 512890', np.cumprod(1 + r_etf), np.ones(len(idx)), idx)

h = pd.Series(held, index=idx).astype(bool)
re, ri = pd.Series(r_etf, index=idx), pd.Series(r_idx, index=idx)
print(f'  空仓占比 {1 - h.mean():.1%}；空仓期 512890 日均 {re[~h].mean()*100:+.3f}%（指数 {ri[~h].mean()*100:+.3f}%）')
print(f'  512890 全期年化 {(np.prod(1 + re) ** (240 / len(idx)) - 1) * 100:.2f}%  '
      f'H20269 {(np.prod(1 + ri) ** (240 / len(idx)) - 1) * 100:.2f}%  差 {(np.prod(1 + re) ** (240 / len(idx)) - np.prod(1 + ri) ** (240 / len(idx))) * 100:.2f}pp')
