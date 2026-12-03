"""三个提速方向 × 组合：T+1 开盘 / 0AMV 破 MA5 减半 / 单日暴跌当日清。"""

import itertools
import random
import sys
import time
from pathlib import Path

# ---------------- 1) 打补丁 ----------------
p = Path.home() / "private/qbw/app/strategy/b1_gate.py"
s = p.read_text(encoding="utf-8")
orig = s

if '"amv_exit_timing"' not in s:
    s = s.replace('    "amv_liquidate": True,',
                  '    "amv_liquidate": True,\n    "amv_exit_timing": "close",\n'
                  '    "amv_fast_ma": 0,\n    "amv_crash_same_day": False,', 1)
    s = s.replace('    amv_liquidate: bool = True,\n',
                  '    amv_liquidate: bool = True,\n    amv_exit_timing: str = "close",\n'
                  '    amv_fast_ma: int = 0,\n    amv_crash_same_day: bool = False,\n', 1)
    s = s.replace('    "amv_exit": "0AMV 出清信号·全部清仓",',
                  '    "amv_exit": "0AMV 出清信号·全部清仓",\n'
                  '    "amv_fast": "0AMV 破快线·减半",', 1)
    s = s.replace("    liquidate_pending = False\n",
                  "    liquidate_pending = False\n    fast_trimmed = False\n"
                  "    amv_ma_fast = (amv.rolling(amv_fast_ma, min_periods=amv_fast_ma).mean()\n"
                  "                   .to_numpy(dtype=float) if amv_fast_ma else None)\n", 1)

    old_block = """        # ---- 0AMV 出清：昨日出现离场信号 → 今日收盘全部清仓 ----------
        if amv_liquidate and liquidate_pending and positions:"""
    new_block = """        # ---- 0AMV 单日暴跌：当日收盘立即清仓 --------------------------
        if amv_crash_same_day and exits[i] and positions:
            for code in list(positions):
                pos = positions[code]
                series = bars.get(code)
                if series is None:
                    continue
                j = _index_of(series, date_int)
                if j < 0:
                    continue
                px_ = float(series["close"][j])
                if math.isnan(px_) or px_ <= 0:
                    continue
                cash += pos.shares * px_ * (1.0 - _sell_cost(date_int))
                traded_amount += pos.shares * px_
                trades.append({"code": code, "entry_date": pos.entry_date,
                               "exit_date": date_text, "entry_price": pos.entry_price,
                               "exit_price": px_, "shares": pos.shares,
                               "days": i - pos.entry_index, "exit_why": "amv_exit",
                               "ret": (px_ * (1.0 - _sell_cost(date_int)))
                               / (pos.entry_price * (1.0 + _buy_cost(0))) - 1.0})
                positions.pop(code, None)
            liquidate_pending = False

        # ---- 0AMV 破快线：全部持仓减半（各票只减一次） -----------------
        if amv_fast_ma and positions:
            fast_level = float(amv_ma_fast[i]) if not math.isnan(amv_ma_fast[i]) else None
            if fast_level is not None and float(amv.iloc[i]) >= fast_level:
                fast_trimmed = False
            elif (fast_level is not None and float(amv.iloc[i]) < fast_level
                  and not fast_trimmed):
                fast_trimmed = True
                for code in list(positions):
                    pos = positions[code]
                    series = bars.get(code)
                    if series is None:
                        continue
                    j = _index_of(series, date_int)
                    if j < 0:
                        continue
                    px_ = float(series["close"][j])
                    if math.isnan(px_) or px_ <= 0:
                        continue
                    lots = math.floor(pos.shares * 0.5 / 100.0) * 100.0
                    if lots < 100.0 or lots >= pos.shares:
                        continue
                    cash += lots * px_ * (1.0 - _sell_cost(date_int))
                    traded_amount += lots * px_
                    trades.append({"code": code, "entry_date": pos.entry_date,
                                   "exit_date": date_text, "entry_price": pos.entry_price,
                                   "exit_price": px_, "shares": lots,
                                   "days": i - pos.entry_index, "exit_why": "amv_fast",
                                   "ret": (px_ * (1.0 - _sell_cost(date_int)))
                                   / (pos.entry_price * (1.0 + _buy_cost(0))) - 1.0})
                    pos.shares -= lots

        # ---- 0AMV 出清：昨日出现离场信号 → 今日开盘/收盘全部清仓 ------
        if amv_liquidate and liquidate_pending and positions:"""
    s = s.replace(old_block, new_block, 1)
    s = s.replace("""                price = float(series["close"][j])
                if math.isnan(price) or price <= 0:
                    continue
                proceeds = pos.shares * price * (1.0 - _sell_cost(date_int))""",
                  """                price = float(series["open" if amv_exit_timing == "open" else "close"][j])
                if math.isnan(price) or price <= 0:
                    continue
                proceeds = pos.shares * price * (1.0 - _sell_cost(date_int))""", 1)
    p.write_text(s, encoding="utf-8")
print("patched", orig != s, flush=True)

# ---------------- 2) 网格 ----------------
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from app.strategy.amv import DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH, load_amv_series  # noqa: E402
from app.strategy.b1_gate import load_st_intervals, prepare_bars, run_b1_gate_backtest  # noqa: E402

SHADOW = dict(shadow_vol_mult=2.0, shadow_range_min=6.0, shadow_shadow_min=2.0,
              shadow_body_ratio=0.45, shadow_high_ratio=0.97)
SEEDS = random.Random(20251203).sample(range(1, 1_000_000), 100)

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
print("bars", len(bars), flush=True)

amv = load_amv_series(DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH)
st = load_st_intervals()

rows = []
for timing, fast, crash in itertools.product(("close", "open"), (0, 5), (False, True)):
    for seed in SEEDS:
        r = run_b1_gate_backtest(bars, amv, b1, st_intervals=st, max_positions=12,
                                 stop_loss=11.0, big_drop=0.0, shadow_exit=True, seed=seed,
                                 exclude_st=True, white_trim=False, readd_on_signal=False,
                                 cost_model="real", amv_liquidate=True,
                                 amv_exit_timing=timing, amv_fast_ma=fast,
                                 amv_crash_same_day=crash, **SHADOW)
        m = r["metrics"]
        rows.append({"timing": timing, "fast": fast, "crash": crash, "seed": seed,
                     "cagr": m["cagr"], "mdd": m["max_drawdown"], "sharpe": m["sharpe"],
                     "win": m["win_rate"], "exposure": m["exposure"],
                     "trades": m["trade_count"]})
    sub = pd.DataFrame([x for x in rows if x["timing"] == timing and x["fast"] == fast
                        and x["crash"] == crash])
    print(f"{timing:5s} fast={fast} crash={int(crash)} cagr {sub['cagr'].mean()*100:6.2f}% "
          f"mdd {sub['mdd'].mean()*100:6.1f}% sharpe {sub['sharpe'].mean():.2f}", flush=True)

df = pd.DataFrame(rows)
df.to_csv(Path.home() / "private/workspace/speed_raw.csv", index=False)
agg = df.groupby(["timing", "fast", "crash"]).agg(
    cagr=("cagr", "mean"), cagr_se=("cagr", lambda s: s.std(ddof=1) / len(s) ** 0.5),
    mdd=("mdd", "mean"), sharpe=("sharpe", "mean"), win=("win", "mean"),
    exposure=("exposure", "mean"), trades=("trades", "mean")).reset_index()
agg.to_csv(Path.home() / "private/workspace/speed_agg.csv", index=False)
print(agg.to_string(index=False))
