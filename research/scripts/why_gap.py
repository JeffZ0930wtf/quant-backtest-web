"""为什么「只挡新仓」和「清仓」差这么多：把差距拆成可数的机制。"""

from pathlib import Path

import numpy as np
import pandas as pd

from app.strategy.amv import DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH, load_amv_series
from app.strategy.b1_gate import (_gate_signals, load_st_intervals, prepare_bars,
                                  run_b1_gate_backtest)

SHADOW = dict(shadow_vol_mult=2.0, shadow_range_min=6.0, shadow_shadow_min=2.0,
              shadow_body_ratio=0.45, shadow_high_ratio=0.97)

panel = pd.read_parquet("data/screen/b1_daily_qfq.parquet")
b1: dict = {}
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
st_intervals = load_st_intervals()
entries, exits = _gate_signals(amv, entry_threshold=4.0, entry_floor=2.0,
                               amv_stop=-2.3, ma_window=10)
dates = [str(x) for x in amv.index]
exits = np.array(exits)
entries = np.array(entries)
print("== 闸门节奏 ==")
lags = []
for i in range(len(exits)):
    if not exits[i]:
        continue
    nxt = next((j for j in range(i + 1, min(i + 40, len(entries))) if entries[j]), None)
    if nxt is not None:
        lags.append(nxt - i)
lags = np.array(lags)
print(f"出清信号日 {int(exits.sum())}/{len(exits)}（{exits.mean()*100:.0f}%）；"
      f"到下一个入场信号：中位 {np.median(lags):.0f} 天、均值 {lags.mean():.1f} 天、"
      f"≤3 天 {(lags <= 3).mean()*100:.0f}%")

px = pd.read_parquet("data/index/daily/code=000852.SH/data.parquet")
close = px.set_index("trade_date")["close"]
close.index = [str(x) for x in close.index]
close = close.reindex(dates)
print("== 出清信号之后的中证1000 ==")
for h in (5, 20, 60):
    fwd = (close.shift(-h) / close - 1.0).to_numpy()
    on = fwd[exits]
    on = on[~np.isnan(on)]
    allv = fwd[~np.isnan(fwd)]
    print(f"{h:2d} 日：信号后 均值 {on.mean()*100:+.2f}%、下跌概率 {(on < 0).mean()*100:.0f}% "
          f"| 全样本 均值 {allv.mean()*100:+.2f}%、下跌概率 {(allv < 0).mean()*100:.0f}%")

# 持仓归因：用 trades 还原每日持仓数
def analyse(liquidate: bool):
    res = run_b1_gate_backtest(
        bars, amv, b1, st_intervals=st_intervals, max_positions=12, stop_loss=11.0,
        big_drop=0.0, shadow_exit=True, seed=42, exclude_st=True,
        white_trim=False, readd_on_signal=False, cost_model="real",
        amv_liquidate=liquidate, **SHADOW)
    trades = res["trades"]
    if isinstance(trades, pd.DataFrame):
        tr = trades.to_dict("records")
    else:
        tr = trades
    di = {d: i for i, d in enumerate(dates)}
    held = np.zeros(len(dates))
    for t in tr:
        a = di.get(str(t["entry_date"]))
        b = di.get(str(t["exit_date"]))
        if a is None or b is None:
            continue
        for k in range(a, b):
            held[k] += 1
    nav = np.array([p["value"] for p in res["equity"]], dtype=float)
    ret = np.diff(nav) / nav[:-1]
    ret = np.concatenate([[0.0], ret])
    gate_open = np.zeros(len(dates), dtype=bool)
    g = False
    for i in range(len(dates)):
        if exits[i]:
            g = False
        elif entries[i]:
            g = True
        gate_open[i] = g
    mask = (~gate_open) & (held > 0)
    print(f"== {'清仓版' if liquidate else '只挡新仓版'} ==")
    print(f"日均持仓 {held.mean():.2f} 只；持仓且闸门关闭的天数 {int(mask.sum())} "
          f"（{mask.mean()*100:.0f}%），这些天平均持仓 {held[mask].mean():.1f} 只")
    print(f"这些天的组合日均收益 {ret[mask].mean()*100:+.3f}%，其余天 {ret[~mask].mean()*100:+.3f}%；"
          f"这些天累计贡献 {(np.prod(1 + ret[mask]) - 1)*100:+.1f}%")
    print(f"组合总收益 {(np.prod(1 + ret) - 1)*100:+.1f}%；指数同期 "
          f"{(close.iloc[-1] / close.iloc[0] - 1)*100:+.1f}%")

analyse(False)
analyse(True)
