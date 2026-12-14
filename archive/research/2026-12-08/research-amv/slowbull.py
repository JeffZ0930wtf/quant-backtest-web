"""慢牛段单独回测：机械定义慢牛段（事后分类），逐段看各策略 vs 买入持有。"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
amv = B.load_amv()
idx = B.load_px('csi1000')['close']
etf = B.load_px('etf512100_qfq')
ETF0 = pd.Timestamp('2016-11-04')
arr = idx.values
N = len(arr)


def slow_bull_segments(hor=120, rth=0.15, mth=-0.10, minlen=60):
    fr = np.full(N, np.nan)
    fm = np.full(N, np.nan)
    for i in range(N - hor):
        w = arr[i:i + hor + 1]
        peak = np.maximum.accumulate(w)
        fr[i] = w[-1] / w[0] - 1
        fm[i] = (w / peak - 1).min()
    m = pd.Series((fr >= rth) & (fm >= mth), index=idx.index).fillna(False)
    segs, cur, prev = [], None, None
    for t, ok in m.items():
        if ok and cur is None:
            cur = t
        elif not ok and cur is not None:
            segs.append((cur, prev)); cur = None
        if ok:
            prev = t
    if cur is not None:
        segs.append((cur, prev))
    ext = [(a, idx.index[min(idx.index.get_loc(b) + hor, N - 1)]) for a, b in segs]
    merged = []
    for a, b in sorted(ext):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return [(a, b) for a, b in merged if idx.index.get_loc(b) - idx.index.get_loc(a) >= minlen]


segs = [s for s in slow_bull_segments() if s[1] >= ETF0]
print('=== 慢牛段（事后分类：未来120日涨幅≥15% 且期间最大回撤≤10%；连续≥60交易日；仅 ETF 可交易期）===')
for i, (a, b) in enumerate(segs):
    seg = idx.loc[a:b]
    a2 = max(a, ETF0)
    seg2 = idx.loc[a2:b]
    print(f'#{i+1} {a2.date()} ~ {b.date()}  {len(seg2):3d}天  指数 {(seg2.iloc[-1]/seg2.iloc[0]-1)*100:+6.1f}%'
          f'  最大回撤 {((seg2/seg2.cummax()-1).min())*100:5.1f}%  年化波动 {(seg2.pct_change().std()*np.sqrt(252))*100:4.1f}%')

CFG = {
    'V0 原始': dict(use_ma=False, intraday=None, same_day=False),
    'V1 +MA13': dict(use_ma=True, intraday=None, same_day=False),
    'V4 峰值4%': dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False),
    'V4+3日': dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False, use3=True),
    'V4+保本': dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False, breakeven='eod'),
}

rows = []
for i, (a, b) in enumerate(segs):
    a2 = max(a, ETF0)
    bh = etf['close'].loc[a2:b]
    bh_ret = (bh.iloc[-1] / bh.iloc[0] - 1) * 100
    for name, kw in CFG.items():
        nav, held, tr = run(etf, amv, start=a2, end=b, **kw)
        pf = B.perf(nav, held)
        rows.append(dict(ep=f'#{i+1}', span=f'{a2.date()}~{b.date()}', strat=name,
                         ret=pf['total'] * 100, bh=bh_ret, mdd=pf['mdd'] * 100,
                         expo=pf['exposure'] * 100, n=len(tr)))
o = pd.DataFrame(rows)
o.to_csv(os.path.join(DATA, 'slowbull.csv'), index=False, encoding='utf-8-sig')

print('\n=== 每段收益（%，括号内为超额）===')
piv = o.pivot(index='span', columns='strat', values='ret')
bh = o.groupby('span')['bh'].first()
tbl = pd.DataFrame(index=piv.index)
tbl['指数'] = bh.round(1)
for c in piv.columns:
    tbl[c] = [f'{v:+.1f} ({v-b:+.1f})' for v, b in zip(piv[c], bh)]
print(tbl.to_string())

print('\n=== 每段持仓占比（%）===')
print(o.pivot(index='span', columns='strat', values='expo').round(0).to_string())

print('\n=== 慢牛段汇总 ===')
for name in CFG:
    s = o[o['strat'] == name]
    comp = (np.prod(1 + s['ret'] / 100) - 1) * 100
    bhc = (np.prod(1 + s['bh'] / 100) - 1) * 100
    print(f'{name:<10s} 复合 {comp:7.1f}%  指数 {bhc:7.1f}%  超额 {comp-bhc:+6.1f}pp  '
          f'平均每段 {(s["ret"]-s["bh"]).mean():+5.1f}pp  平均持仓 {s["expo"].mean():3.0f}%  合计 {s["n"].sum():3d} 笔')
print(f'{"买入持有":<10s} 复合 {bhc:7.1f}%')
