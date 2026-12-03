"""0AMV 出清信号是否清仓：base（只挡新开仓） vs liq（次日收盘全清）。"""

import random
import time
from pathlib import Path

import pandas as pd

from app.strategy.amv import DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH, load_amv_series
from app.strategy.b1_gate import load_st_intervals, prepare_bars, run_b1_gate_backtest

SEEDS = random.Random(20251203).sample(range(1, 1_000_000), 100)
SHADOW = dict(shadow_vol_mult=2.0, shadow_range_min=6.0, shadow_shadow_min=2.0,
              shadow_body_ratio=0.45, shadow_high_ratio=0.97)
WINDOWS = {"full": (None, None), "recent": ("20240101", "20261231")}
POSITIONS = [10, 12, 15]

panel = pd.read_parquet("data/screen/b1_daily_qfq.parquet")
b1: dict = {}
for date, group in panel.groupby("trade_date", sort=False):
    b1[str(date)] = sorted(
        ((str(c), float(s)) for c, s in zip(group["code"], group["score"])),
        key=lambda item: (-item[1], item[0]),
    )
codes = sorted({c for pairs in b1.values() for c, _ in pairs})
bars = {}
started = time.time()
for code in codes:
    path = Path("data") / "stock" / "daily" / f"code={code}" / "data.parquet"
    if not path.exists():
        continue
    prepared = prepare_bars(pd.read_parquet(path))
    if prepared is not None:
        bars[code] = prepared
print("bars", len(bars), f"{time.time()-started:.0f}s", flush=True)

amv = load_amv_series(DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH)
st_intervals = load_st_intervals()

rows = []
for window, (start, end) in WINDOWS.items():
    for positions in POSITIONS:
        for mode in ("base", "liq"):
            for seed in SEEDS:
                result = run_b1_gate_backtest(
                    bars, amv, b1, st_intervals=st_intervals, start=start, end=end,
                    max_positions=positions, stop_loss=11.0, big_drop=0.0,
                    shadow_exit=True, seed=seed, exclude_st=True,
                    white_trim=False, readd_on_signal=False,
                    cost_model="real", amv_liquidate=(mode == "liq"), **SHADOW,
                )
                m = result["metrics"]
                by = {}
                trades_obj = result.get("trades")
                if isinstance(trades_obj, pd.DataFrame):
                    exits_series = trades_obj.get("exit_why")
                    if exits_series is not None:
                        for key, cnt in exits_series.value_counts().items():
                            by[str(key)] = int(cnt)
                elif trades_obj:
                    for t in trades_obj:
                        by[t["exit_why"]] = by.get(t["exit_why"], 0) + 1
                rows.append({"window": window, "positions": positions, "mode": mode,
                             "seed": seed, "cagr": m["cagr"], "mdd": m["max_drawdown"],
                             "total": m["total_return"], "sharpe": m["sharpe"],
                             "win": m["win_rate"], "trades": m["trade_count"],
                             "exposure": m["exposure"], "amv_exit": by.get("amv_exit", 0),
                             "gate_days": result.get("gate_days", 0)})
        sub = pd.DataFrame([r for r in rows if r["window"] == window and r["positions"] == positions])
        base = sub[sub["mode"] == "base"]
        liq = sub[sub["mode"] == "liq"]
        print(f"{window:6s} pos={positions:2d} base {base['cagr'].mean()*100:6.2f}% "
              f"mdd {base['mdd'].mean()*100:6.1f}% | liq {liq['cagr'].mean()*100:6.2f}% "
              f"mdd {liq['mdd'].mean()*100:6.1f}% | amv_exit {liq['amv_exit'].mean():.0f}",
              flush=True)

out = pd.DataFrame(rows)
out.to_csv(Path("~/private/workspace/amv_liq_raw.csv").expanduser(), index=False)
agg = out.groupby(["window", "positions", "mode"]).agg(
    cagr=("cagr", "mean"), cagr_se=("cagr", lambda s: s.std(ddof=1) / len(s) ** 0.5),
    mdd=("mdd", "mean"), sharpe=("sharpe", "mean"), win=("win", "mean"),
    exposure=("exposure", "mean"), trades=("trades", "mean"),
    amv_exit=("amv_exit", "mean")).reset_index()
agg.to_csv(Path("~/private/workspace/amv_liq_agg.csv").expanduser(), index=False)
print(agg.to_string(index=False))
