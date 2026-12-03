"""验证「高位巨量长影线」判定：洛阳钼业样本 + 全市场触发频率。"""
import random
from pathlib import Path

import numpy as np
import pandas as pd

from app.strategy.b1_gate import _shadow_mode, prepare_bars

data_dir = Path("data")
bar_dir = data_dir / "stock" / "daily"


def show(code: str, date: str) -> None:
    frame = pd.read_parquet(bar_dir / f"code={code}" / "data.parquet")
    series = prepare_bars(frame)
    dates = series["dates"].astype(str)
    idx = int(np.where(dates == date)[0][0])
    mode = _shadow_mode(
        series, idx, vol_mult=2.0, range_min=6.0, shadow_min=2.0, body_ratio=0.45, high_ratio=0.97
    )
    j = idx
    high = series["high"][j]
    low = series["low"][j]
    open_ = series["open"][j]
    close = series["close"][j]
    prev = series["close"][j - 1]
    print(
        f"{code} {date} O{open_:.2f} H{high:.2f} L{low:.2f} C{close:.2f} 昨收{prev:.2f} "
        f"量比(vs20){series['volume'][j] / series['vol_ma20'][j]:.2f} "
        f"high/hi60={high / series['hi60'][j]:.3f} "
        f"振幅{(high - low) / prev * 100:.2f}% 上影{(high - max(close, open_)) / prev * 100:.2f}% "
        f"下影{(min(close, open_) - low) / prev * 100:.2f}% 实体{abs(close - open_) / prev * 100:.2f}% "
        f"→ {mode}"
    )


show("603993.SH", "20260129")
show("603993.SH", "20260128")
show("603993.SH", "20260130")

codes = sorted(p.name.split("=")[1] for p in bar_dir.glob("code=*"))
random.Random(7).shuffle(codes)
sample = codes[:400]
bear = bull = bars = 0
recent = []
for code in sample:
    try:
        frame = pd.read_parquet(bar_dir / f"code={code}" / "data.parquet")
    except Exception:
        continue
    series = prepare_bars(frame)
    if series is None:
        continue
    dates = series["dates"]
    for j in range(60, len(dates)):
        if dates[j] < 20200101:
            continue
        mode = _shadow_mode(
            series, j, vol_mult=2.0, range_min=6.0, shadow_min=2.0, body_ratio=0.45, high_ratio=0.97
        )
        bars += 1
        if mode == "bear":
            bear += 1
            if len(recent) < 6:
                recent.append((code, int(dates[j]), round(float(series["close"][j]), 2)))
        elif mode == "bull":
            bull += 1

print(f"样本 {len(sample)} 只 / {bars} 根日线（2020 起）：阴 {bear}、阳 {bull}、合计 {bear + bull} "
      f"= 每千根 {(bear + bull) / max(bars, 1) * 1000:.2f} 根")
print("样例：", recent)
