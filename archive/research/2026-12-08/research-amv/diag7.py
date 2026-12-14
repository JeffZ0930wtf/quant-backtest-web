"""Why the strategy lags in bull markets: exact log-decomposition of the gap."""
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

nav4, held4, tr4 = run(px, amv, use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False, start=S)
nav1, held1, tr1 = run(px, amv, use_ma=True, intraday=None, same_day=False, start=S)

idx = px['close'].reindex(nav4.index).ffill()
ri = np.log(idx / idx.shift(1))
rn = np.log(nav4 / nav4.shift(1))
d = (rn - ri).fillna(0)

h = pd.Series(held4, index=nav4.index).astype(bool)
prev = h.shift(1).fillna(False).astype(bool)
state = np.where(h & prev, 'held', np.where(~h & ~prev, 'flat', 'edge'))
st = pd.Series(state, index=nav4.index)

df = pd.DataFrame({'d': d, 'st': st, 'ri': ri})
yr = df.index.year
print('=== 逐年：对数差距分解（策略 - 买入持有）===')
print('year   strat%   bh%    exposure   n_tr   held贡献  flat贡献  edge贡献   合计')
rows = []
for y in sorted(set(yr)):
    m = yr == y
    s = nav4[m]; b = idx[m]
    c0 = nav4[nav4.index < s.index[0]]
    base_s = c0.iloc[-1] if len(c0) else s.iloc[0]
    c0b = idx[idx.index < s.index[0]]
    base_b = c0b.iloc[-1] if len(c0b) else b.iloc[0]
    strat = (s.iloc[-1] / base_s - 1) * 100
    bh = (b.iloc[-1] / base_b - 1) * 100
    sub = df[m]
    held_c = sub.loc[sub.st == 'held', 'd'].sum() * 100
    flat_c = sub.loc[sub.st == 'flat', 'd'].sum() * 100
    edge_c = sub.loc[sub.st == 'edge', 'd'].sum() * 100
    ntr = ((pd.to_datetime(tr4['entry_date']).dt.year == y)).sum()
    rows.append((y, strat, bh, h[m].mean() * 100, ntr, held_c, flat_c, edge_c, held_c + flat_c + edge_c))
    print('%4d  %+7.1f %+7.1f  %7.1f%%  %4d  %+8.2f %+9.2f %+8.2f %+8.2f' % rows[-1])

print('\n=== 空仓日指数表现：牛市年 vs 熊市年 ===')
for y in [2019, 2021, 2024, 2025, 2018, 2022, 2026]:
    m = (yr == y) & (df.st == 'flat')
    mh = (yr == y) & (df.st == 'held')
    print('%4d  空仓日 %3d 天，指数日均 %+.3f%%（年化 %+.1f%%） | 持仓日 %3d 天，指数日均 %+.3f%%' %
          (y, m.sum(), df.loc[m, 'ri'].mean() * 100, (np.exp(df.loc[m, 'ri'].mean() * 250) - 1) * 100,
           mh.sum(), df.loc[mh, 'ri'].mean() * 100))

print('\n=== 卖出后指数继续涨多少（前向 20 交易日收益）===')
for tag, tr in [('V4', tr4), ('V1', tr1)]:
    fwd = []
    for _, r in tr.iterrows():
        e = pd.Timestamp(r['exit_date'])
        i = px.index.get_loc(e)
        if i + 20 < len(px):
            fwd.append(px['close'].iloc[i + 20] / px['close'].iloc[i] - 1)
    fwd = np.array(fwd) * 100
    fwd_entry = []
    for _, r in tr.iterrows():
        e = pd.Timestamp(r['entry_date'])
        i = px.index.get_loc(e)
        if i + 20 < len(px):
            fwd_entry.append(px['close'].iloc[i + 20] / px['close'].iloc[i] - 1)
    fwd_entry = np.array(fwd_entry) * 100
    print('%s  卖出后 20 日指数均值 %+.2f%%（中位 %+.2f%%，上涨占比 %.0f%%） | 买入后 20 日均值 %+.2f%%' %
          (tag, fwd.mean(), np.median(fwd), (fwd > 0).mean() * 100, fwd_entry.mean()))

print('\n=== 牛市里最赚钱的 10 天，你在不在场 ===')
for y in [2019, 2020, 2021, 2024, 2025]:
    m = idx.index.year == y
    s = idx[m].sort_values()
    r = (idx.pct_change())[m].sort_values(ascending=False).head(10)
    inma = sum(1 for t in r.index if h[t])
    print('%4d  年内最大 10 个涨幅日，持仓 %d 天；这 10 天累计 %+.1f%%，其中你在场拿到 %+.1f%%' %
          (y, inma, r.sum() * 100, r[[t for t in r.index if h[t]]].sum() * 100))

print('\n=== 每次空仓的时长（交易日）与牛市中的表现 ===')
flat_runs = []
run_ = 0
for t in range(len(h)):
    if not h.iloc[t]:
        run_ += 1
    else:
        if run_:
            flat_runs.append(run_)
        run_ = 0
if run_:
    flat_runs.append(run_)
fr = np.array(flat_runs)
print('空仓段 n=%d  平均 %.1f 天  中位 %.0f 天  最长 %d 天  超过 20 天的占 %.0f%%' %
      (len(fr), fr.mean(), np.median(fr), fr.max(), (fr > 20).mean() * 100))

print('\n=== 0AMV 单日 >=+4% 信号的年度分布（牛市里信号更少？）===')
pct = amv.pct_change() * 100
sig = pct >= 4
for y in range(2017, 2027):
    print('%4d  %d 次' % (y, int(sig[sig.index.year == y].sum())), end='  ')
print()
