"""持仓归因：闸门关闭但仍持仓的那些天，贡献了多少收益/亏损。"""

from pathlib import Path

import numpy as np
import pandas as pd

from app.strategy.amv import DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH, load_amv_series
from app.strategy.b1_gate import _gate_signals, load_st_intervals, prepare_bars, run_b1_gate_backtest

SHADOW = dict(shadow_vol_mult=2.0, shadow_range_min=6.0, shadow_shadow_min=2.0,
              shadow_body_ratio=0.45, shadow_high_ratio=0.97)

panel = pd.read_parquet("data/screen/b1_daily_qfq.parquet")
b1 = {}
for date, group in panel.groupby("trade_date", sort=False):
    b1[str(date)] = sorted(((str(c), float(s)) for c, s in zip(group["code"], group["score"])),
                           key=lambda item: (-item[1], item[0]))
codes = sorted({c for pairs in b1.values() for c, _ in pairs})
bars = {}
for code in codes:
    path = Path("data") / "stock" / "daily" / f"code={code}" / "data.parquet"
    if not path.exists():
        continue
    prepared = prepare_bars(pd.read_parquet(path))
    if prepared is not None:
        bars[code] = prepared

amv = load_amv_series(DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH)
st = load_st_intervals()
entries, exits = _gate_signals(amv, entry_threshold=4.0, entry_floor=2.0, amv_stop=-2.3, ma_window=10)
entries = np.array(entries, dtype=bool)
exits = np.array(exits, dtype=bool)


def analyse(liquidate):
    res = run_b1_gate_backtest(bars, amv, b1, st_intervals=st, max_positions=12, stop_loss=11.0,
                               big_drop=0.0, shadow_exit=True, seed=42, exclude_st=True,
                               white_trim=False, readd_on_signal=False, cost_model="real",
                               amv_liquidate=liquidate, **SHADOW)
    dates = [str(d) for d in res["dates"]]
    di = {d: i for i, d in enumerate(dates)}
    held = np.zeros(len(dates))
    tr = res["trades"].to_dict("records") if isinstance(res["trades"], pd.DataFrame) else res["trades"]
    for t in tr:
        a, b = di.get(str(t["entry_date"])), di.get(str(t["exit_date"]))
        if a is None or b is None:
            continue
        held[a:b] += 1
    nav = np.asarray(res["values"], dtype=float)
    ret = np.concatenate([[0.0], np.diff(nav) / nav[:-1]])
    gate = np.zeros(len(dates), dtype=bool)
    g = False
    for i in range(len(dates)):
        if exits[i]:
            g = False
        elif entries[i]:
            g = True
        gate[i] = g
    mask = (~gate) & (held > 0)
    name = "清仓版" if liquidate else "只挡新仓版"
    print(f"[{name}] 日均持仓 {held.mean():.2f} 只；闸门关但持仓的天数 {int(mask.sum())}"
          f"（占 {mask.mean()*100:.0f}%），这些天平均持仓 {held[mask].mean() if mask.any() else 0:.1f} 只")
    print(f"  这些天组合日均 {ret[mask].mean()*100:+.3f}%，其余天 {ret[~mask].mean()*100:+.3f}%；"
          f"这些天累计 {(np.prod(1 + ret[mask]) - 1)*100:+.1f}%")
    print(f"  总收益 {(np.prod(1 + ret) - 1)*100:+.1f}%，年化 {res['metrics']['cagr']*100:+.2f}%，"
          f"回撤 {res['metrics']['max_drawdown']*100:.1f}%")


print("出清信号日 %d/%d（%.0f%%）" % (int(exits.sum()), len(exits), exits.mean() * 100))
analyse(False)
analyse(True)
