import os
import numpy as np, pandas as pd
import backtest as B

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
idx = B.load_px('csi1000')['close']
arr = idx.values
N = len(arr)

# 年线视角
print('=== 中证1000 年度统计（全历史）===')
yr = []
for y in range(2005, 2027):
    seg = idx[idx.index.year == y]
    if len(seg) < 20:
        continue
    peak = seg.cummax()
    yr.append(dict(year=y, ret=(seg.iloc[-1] / seg.iloc[0] - 1) * 100,
                   mdd=((seg / peak - 1).min()) * 100,
                   vol=(seg.pct_change().std() * np.sqrt(252)) * 100))
yy = pd.DataFrame(yr)
print(yy.round(1).to_string(index=False))

# 事前不可知、事后可分类的「慢牛段」：未来 60 日涨幅≥8% 且期间回撤≤6%
def fwd_stats(hor=60):
    fr = np.full(N, np.nan); fm = np.full(N, np.nan)
    for i in range(N - hor):
        w = arr[i:i + hor + 1]
        peak = np.maximum.accumulate(w)
        fr[i] = w[-1] / w[0] - 1
        fm[i] = (w / peak - 1).min()
    return fr, fm

for hor, rth, mth in [(60, 0.08, -0.06), (60, 0.10, -0.08), (120, 0.15, -0.10), (120, 0.18, -0.12)]:
    fr, fm = fwd_stats(hor)
    m = pd.Series((fr >= rth) & (fm >= mth), index=idx.index)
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
    # 向右延伸 hor 天
    ext = []
    for a, b in segs:
        j = min(idx.index.get_loc(b) + hor, N - 1)
        ext.append((a, idx.index[j]))
    # 合并重叠
    merged = []
    for a, b in sorted(ext):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    merged = [(a, b) for a, b in merged if idx.index.get_loc(b) - idx.index.get_loc(a) >= 40]
    print(f'\n--- 慢牛段定义: 未来{hor}日涨幅≥{rth:.0%}、期间回撤≤{abs(mth):.0%} ---')
    for a, b in merged:
        seg = idx.loc[a:b]
        print(f'  {a.date()} ~ {b.date()}  {len(seg):3d}天  指数 {(seg.iloc[-1]/seg.iloc[0]-1)*100:+6.1f}%'
              f'  回撤 {((seg/seg.cummax()-1).min())*100:5.1f}%  年化波动 {(seg.pct_change().std()*np.sqrt(252))*100:4.1f}%')
