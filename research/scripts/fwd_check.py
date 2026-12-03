"""诊断：出现「高位巨量长影线」之后，5/10/20 日收益与大盘/全样本比。"""
import random
from pathlib import Path

import numpy as np
import pandas as pd

from app.strategy.b1_gate import _shadow_mode, prepare_bars

bar_dir = Path("data") / "stock" / "daily"
codes = sorted(p.name.split("=")[1] for p in bar_dir.glob("code=*"))
random.Random(7).shuffle(codes)
sample = codes[:400]

events = []
baseline = []
for code in sample:
    try:
        frame = pd.read_parquet(bar_dir / f"code={code}" / "data.parquet")
    except Exception:
        continue
    series = prepare_bars(frame)
    if series is None:
        continue
    close = series["close"]
    dates = series["dates"]
    for j in range(61, len(dates) - 21):
        if dates[j] < 20200101:
            continue
        fwd5 = (close[j + 5] / close[j] - 1) * 100
        fwd10 = (close[j + 10] / close[j] - 1) * 100
        fwd20 = (close[j + 20] / close[j] - 1) * 100
        if not all(np.isfinite(x) for x in (fwd5, fwd10, fwd20)):
            continue
        mode = _shadow_mode(
            series, j, vol_mult=2.0, range_min=6.0, shadow_min=2.0, body_ratio=0.45, high_ratio=0.97
        )
        if mode is None:
            baseline.append((fwd5, fwd10, fwd20))
        else:
            events.append((mode, fwd5, fwd10, fwd20))


def stat(rows, label):
    if not rows:
        print(f"{label}: 无样本")
        return
    arr = np.array(rows, dtype=float)
    print(
        f"{label:14s} n={len(arr):6d}  5日 {arr[:,0].mean():+6.2f}% (胜率 {(arr[:,0]>0).mean()*100:4.1f}%)  "
        f"10日 {arr[:,1].mean():+6.2f}% ({(arr[:,1]>0).mean()*100:4.1f}%)  "
        f"20日 {arr[:,2].mean():+6.2f}% ({(arr[:,2]>0).mean()*100:4.1f}%)"
    )


stat(baseline, "全样本基准")
stat([e[1:] for e in events if e[0] == "bear"], "巨量长影线·阴")
stat([e[1:] for e in events if e[0] == "bull"], "巨量长影线·阳")
