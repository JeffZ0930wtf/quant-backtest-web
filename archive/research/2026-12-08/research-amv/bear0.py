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


for hor, mth in [(60, -0.10), (60, -0.12), (120, -0.15), (120, -0.20)]:
    print(f'\n--- 熊市段: 未来{hor}日跌幅≥{abs(mth):.0%} ---')
    for a, b in segs_by_fwd(hor, mth):
        if b < pd.Timestamp('2016-11-04'):
            continue
        a2 = max(a, pd.Timestamp('2016-11-04'))
        seg = idx.loc[a2:b]
        print(f'  {a2.date()} ~ {b.date()}  {len(seg):3d}天  指数 {(seg.iloc[-1]/seg.iloc[0]-1)*100:+6.1f}%')
