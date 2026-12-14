# -*- coding: utf-8 -*-
"""nav_profile.py：终版策略净值曲线的解剖——逐年、逐段、回撤与水下时间。"""
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run

amv = B.load_amv()
pct = amv.pct_change() * 100
two = pct + pct.shift(1)
f2 = (two >= 4.0) & (pct >= 2.0)
K = dict(e1=4.0, e2=99.0, ent_extra=f2, x_amv=-2.3, ma=10, use_ma=True, intraday=4.0,
         intraday_ref='pos_peak', same_day=True, x_same_day=True, cost_bps=2.0)

px = B.load_px('etf512100_qfq')
st, en = '2016-11-04', '2026-11-30'
nav, held, tr = run(px, amv, start=st, end=en, **K)
ix = px.loc[st:en].index
n = pd.Series(nav, index=ix)
h = pd.Series(held, index=ix).astype(bool)

print('总收益 %.1f%%  年化 %.2f%%  MDD %.2f%%' % ((n.iloc[-1] - 1) * 100,
      ((n.iloc[-1]) ** (240 / len(n)) - 1) * 100, (n / n.cummax() - 1).min() * 100))

print('\n== 逐年 ==')
rows = []
for y, s in n.groupby(n.index.year):
    prev = n[n.index < s.index[0]]
    base = prev.iloc[-1] if len(prev) else 1.0
    r = s.iloc[-1] / base - 1
    dd = (s / s.cummax() - 1).min()
    hh = h[h.index.year == y]
    tt = tr[tr['entry_date'].astype(str).str[:4] == str(y)] if 'entry_date' in tr else pd.DataFrame()
    rows.append((y, r * 100, dd * 100, hh.mean() * 100, len(tt)))
print(pd.DataFrame(rows, columns=['年', '收益%', '年内回撤%', '持仓%', '开仓笔数']).round(1).to_string(index=False))

print('\n== 前 5 大回撤（峰→谷→修复）==')
cm = n.cummax()
dd = n / cm - 1
segs = []
i = 0
idx = n.index
while i < len(n):
    if dd.iloc[i] < -0.005:
        j = i
        while j + 1 < len(n) and dd.iloc[j + 1] < -0.005:
            j += 1
        peak = n.iloc[:i].idxmax() if i > 0 else idx[0]
        trough = n.iloc[i:j + 1].idxmin()
        depth = dd.iloc[i:j + 1].min()
        after = n.iloc[j + 1:]
        rec = after[after >= n.loc[peak]].index
        rec_date = rec[0] if len(rec) else None
        segs.append((peak.date(), trough.date(), depth * 100,
                     (rec_date.date() if rec_date is not None else None),
                     (rec_date - peak).days if rec_date is not None else None))
        i = j + 1
    else:
        i += 1
sdf = pd.DataFrame(segs, columns=['峰值', '谷底', '深度%', '收复日', '水下天']).sort_values('深度%')
print(sdf.head(5).round(2).to_string(index=False))

print('\n== 水下时间 ==')
under = (dd < -0.001)
runs = []
cur = 0
for u in under:
    if u:
        cur += 1
    else:
        if cur:
            runs.append(cur)
        cur = 0
if cur:
    runs.append(cur)
runs = np.array(runs)
print(f'水下占比 {under.mean()*100:.1f}%  最长 {runs.max()} 天  中位 {np.median(runs):.0f} 天  次数 {len(runs)}')

print('\n== 最强的 5 段上涨（≥20 个交易日）==')
sw = []
i = 0
while i < len(n) - 20:
    j = i + 20
    gain = n.iloc[j] / n.iloc[i] - 1
    sw.append((idx[i].date(), idx[j].date(), gain * 100))
    i += 5
swd = pd.DataFrame(sw, columns=['起', '止', '涨幅%']).sort_values('涨幅%', ascending=False)
print(swd.head(5).round(1).to_string(index=False))

r1 = n.pct_change(240).dropna() * 100
print(f'\n滚动一年收益：最低 {r1.min():.1f}%  最高 {r1.max():.1f}%  中位 {r1.median():.1f}%  '
      f'负值占比 {(r1 < 0).mean()*100:.1f}%')
print('全年新高天数占比 %.1f%%' % ((n >= n.cummax() - 1e-12).mean() * 100))
