"""熊市段单独回测：机械定义熊市段（事后分类），看各策略的保护效果。"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
amv = B.load_amv()
idx = B.load_px('csi1000')['close']
arr = idx.values
N = len(arr)
ETF0 = pd.Timestamp('2016-11-04')


def segs_by_fwd(hor=60, mth=-0.10, minlen=40):
    fr = np.full(N, np.nan)
    for i in range(N - hor):
        fr[i] = arr[i + hor] / arr[i] - 1
    m = pd.Series(fr <= mth, index=idx.index).fillna(False)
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


SEGS = [(a, b) for a, b in segs_by_fwd(60, -0.10) if b >= ETF0]
CFG = {
    'V0 原始': dict(use_ma=False, intraday=None, same_day=False),
    'V1 +MA13': dict(use_ma=True, intraday=None, same_day=False),
    'V4 峰值4%': dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False),
    'V4+3日': dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False, use3=True),
}
px = B.load_px('etf512100_qfq')

print('=== 熊市段（事后分类：未来60日跌幅≥10%，连续扩展；中证1000）===')
rows = []
for i, (a, b) in enumerate(SEGS):
    a2 = max(a, ETF0)
    bh = px['close'].loc[a2:b]
    bh_ret = (bh.iloc[-1] / bh.iloc[0] - 1) * 100
    rec = dict(ep=f'#{i+1}', span=f'{a2.date()}~{b.date()}', days=len(bh), bh=bh_ret)
    for name, kw in CFG.items():
        nav, held, tr = run(px, amv, start=a2, end=b, **kw)
        pf = B.perf(nav, held)
        rec[name] = pf['total'] * 100
        rec[name + '_expo'] = pf['exposure'] * 100
        rec[name + '_mdd'] = pf['mdd'] * 100
    rows.append(rec)
o = pd.DataFrame(rows)
o.to_csv(os.path.join(DATA, 'bear.csv'), index=False, encoding='utf-8-sig')

show = o[['ep', 'span', 'days', 'bh'] + list(CFG)].copy()
show.columns = ['段', '区间', '天数', '指数'] + list(CFG)
print(show.round(1).to_string(index=False))

print('\n=== 每段持仓占比（%）===')
e = o[['ep'] + [c + '_expo' for c in CFG]].copy()
e.columns = ['段'] + list(CFG)
print(e.round(0).to_string(index=False))

print('\n=== 熊市段汇总（复合）===')
bhc = (np.prod(1 + o['bh'] / 100) - 1) * 100
print(f'{"指数":<10s} 复合 {bhc:7.1f}%')
for name in CFG:
    comp = (np.prod(1 + o[name] / 100) - 1) * 100
    print(f'{name:<10s} 复合 {comp:7.1f}%  超额 {comp-bhc:+6.1f}pp  平均每段 {(o[name]-o["bh"]).mean():+5.1f}pp  '
          f'平均持仓 {o[name+"_expo"].mean():3.0f}%')

# ---------- 跨标的：同一批熊市段 ----------
print('\n=== 跨标的：同一批熊市段里的 V4 表现 ===')
ASSETS = [('上证50', 'etf510050'), ('沪深300', 'etf510300'), ('中证500', 'etf510500'),
          ('中证1000', 'etf512100_qfq'), ('中证2000', 'idx2000')]
for name, key in ASSETS:
    p = B.load_px(key)
    comp_s, comp_b, expo = [], [], []
    for a, b in SEGS:
        a2 = max(a, ETF0, p.index[0])
        if a2 >= b:
            continue
        bh = p['close'].loc[a2:b]
        nav, held, tr = run(p, amv, start=a2, end=b, use_ma=True, intraday=4.0,
                            intraday_ref='pos_peak', same_day=False)
        pf = B.perf(nav, held)
        comp_s.append(pf['total'] * 100)
        comp_b.append((bh.iloc[-1] / bh.iloc[0] - 1) * 100)
        expo.append(pf['exposure'] * 100)
    s = (np.prod(1 + np.array(comp_s) / 100) - 1) * 100
    bb = (np.prod(1 + np.array(comp_b) / 100) - 1) * 100
    print(f'{name:<10s} 指数 {bb:+7.1f}%   V4 {s:+7.1f}%   超额 {s-bb:+6.1f}pp   平均持仓 {np.mean(expo):3.0f}%')
