"""0AMV 跌破 MA10：全清 vs 只减半。"""

import random
from pathlib import Path

import numpy as np
import pandas as pd

p = Path.home() / "private/qbw/app/strategy/b1_gate.py"
s = p.read_text(encoding="utf-8")
orig = s

if '"amv_exit_mode"' not in s:
    s = s.replace('    "amv_crash_same_day": False,',
                  '    "amv_crash_same_day": False,\n'
                  '    "amv_exit_mode": "full",\n    "amv_trim_ma": 10,', 1)
    s = s.replace('    amv_crash_same_day: bool = False,\n',
                  '    amv_crash_same_day: bool = False,\n'
                  '    amv_exit_mode: str = "full",\n    amv_trim_ma: int = 10,\n', 1)
    s = s.replace("    liquidate_pending = False\n",
                  "    liquidate_pending = False\n    trim_pending = False\n"
                  "    _pct_arr = amv.pct_change().to_numpy(dtype=float) * 100.0\n"
                  "    _trim_ma_arr = amv.rolling(amv_trim_ma, min_periods=amv_trim_ma).mean().to_numpy(dtype=float)\n",
                  1)
    # 触发信号：分「暴跌」与「跌破 MA10」两类
    s = s.replace("        liquidate_pending = bool(exits[i])\n",
                  "        if amv_exit_mode == \"trim\" and exits[i]:\n"
                  "            _p = float(_pct_arr[i]) if not math.isnan(_pct_arr[i]) else 0.0\n"
                  "            _lv = float(amv.iloc[i])\n"
                  "            _ma = float(_trim_ma_arr[i]) if not math.isnan(_trim_ma_arr[i]) else None\n"
                  "            if _p <= amv_stop:\n"
                  "                liquidate_pending = True\n"
                  "            elif _ma is not None and _lv < _ma:\n"
                  "                trim_pending = True\n"
                  "        else:\n"
                  "            liquidate_pending = bool(exits[i])\n", 1)
    # 减半执行块
    s = s.replace("        # ---- 0AMV 出清：昨日出现离场信号 → 今日开盘/收盘全部清仓 ------\n",
                  """        # ---- 0AMV 跌破 MA10：昨日信号 → 今日收盘减半 -------------------
        if amv_exit_mode == "trim" and trim_pending and positions:
            trim_pending = False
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
                               "days": i - pos.entry_index, "exit_why": "amv_half",
                               "ret": (px_ * (1.0 - _sell_cost(date_int)))
                               / (pos.entry_price * (1.0 + _buy_cost(0))) - 1.0})
                pos.shares -= lots

        # ---- 0AMV 出清：昨日出现离场信号 → 今日开盘/收盘全部清仓 ------
""", 1)
    s = s.replace('    "amv_fast": "0AMV 破快线·减半",',
                  '    "amv_fast": "0AMV 破快线·减半",\n    "amv_half": "0AMV 跌破 MA10·减半",', 1)
    p.write_text(s, encoding="utf-8")
print("patched", orig != s, flush=True)

from app.strategy.amv import DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH, load_amv_series  # noqa: E402
from app.strategy.b1_gate import load_st_intervals, prepare_bars, run_b1_gate_backtest  # noqa: E402

SHADOW = dict(shadow_vol_mult=2.0, shadow_range_min=6.0, shadow_shadow_min=2.0,
              shadow_body_ratio=0.45, shadow_high_ratio=0.97)
SEEDS = random.Random(20251203).sample(range(1, 1_000_000), 100)
panel = pd.read_parquet("data/screen/b1_daily_qfq.parquet")
b1 = {}
for date, group in panel.groupby("trade_date", sort=False):
    b1[str(date)] = sorted(((str(c), float(sc)) for c, sc in zip(group["code"], group["score"])),
                           key=lambda it: (-it[1], it[0]))
codes = sorted({c for pairs in b1.values() for c, _ in pairs})
bars = {}
for code in codes:
    fp = Path("data") / "stock" / "daily" / f"code={code}" / "data.parquet"
    if fp.exists():
        b = prepare_bars(pd.read_parquet(fp))
        if b is not None:
            bars[code] = b
amv = load_amv_series(DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH)
st = load_st_intervals()
print("bars", len(bars), flush=True)

VARIANTS = [("full", 10), ("trim", 10), ("trim", 5), ("trim", 20)]
rows = []
for mode, trim_ma in VARIANTS:
    for seed in SEEDS:
        r = run_b1_gate_backtest(bars, amv, b1, st_intervals=st, max_positions=12,
                                 stop_loss=11.0, big_drop=0.0, shadow_exit=True, seed=seed,
                                 exclude_st=True, white_trim=False, readd_on_signal=False,
                                 cost_model="real", amv_liquidate=True,
                                 amv_exit_mode=mode, amv_trim_ma=trim_ma, **SHADOW)
        m = r["metrics"]
        rows.append({"variant": f"{mode}-MA{trim_ma}", "seed": seed, "cagr": m["cagr"],
                     "mdd": m["max_drawdown"], "sharpe": m["sharpe"], "win": m["win_rate"],
                     "exposure": m["exposure"], "trades": m["trade_count"]})
    sub = pd.DataFrame([x for x in rows if x["variant"] == f"{mode}-MA{trim_ma}"])
    print(f"{mode}-MA{trim_ma}: cagr {sub['cagr'].mean()*100:5.2f}% mdd {sub['mdd'].mean()*100:6.1f}% "
          f"sharpe {sub['sharpe'].mean():.3f} win {sub['win'].mean()*100:4.1f}% "
          f"expo {sub['exposure'].mean()*100:4.1f}% trades {sub['trades'].mean():.0f}", flush=True)

df = pd.DataFrame(rows)
df.to_csv(Path.home() / "private/workspace/trim_raw.csv", index=False)
print(df.groupby("variant").agg(cagr=("cagr", "mean"), mdd=("mdd", "mean"),
                                sharpe=("sharpe", "mean")).to_string())
