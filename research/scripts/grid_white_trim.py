"""v3 网格：白线减1/3 + 新B1补回 + 黄线清仓，对比 v2 原样；3~10 只 × 20 个种子。"""

import time
from pathlib import Path

import pandas as pd

from app.backtest.runs import BacktestRunStore
from app.core.config import get_settings
from app.strategy.amv import DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH, load_amv_series
from app.strategy.b1_gate import load_st_intervals, prepare_bars, run_b1_gate_backtest

SEEDS = [1, 3, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59, 61, 67, 71, 73]
SHADOW = dict(shadow_vol_mult=2.0, shadow_range_min=6.0, shadow_shadow_min=2.0,
              shadow_body_ratio=0.45, shadow_high_ratio=0.97)
WINDOWS = {"full": (None, None), "recent": ("20240101", "20261231")}

data_dir = Path("data")
panel = pd.read_parquet("data/screen/b1_daily_noj.parquet")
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
    path = data_dir / "stock" / "daily" / f"code={code}" / "data.parquet"
    if not path.exists():
        continue
    prepared = prepare_bars(pd.read_parquet(path))
    if prepared is not None:
        bars[code] = prepared
print("bars", len(bars), f"{time.time()-started:.0f}s", flush=True)

amv = load_amv_series(DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH)
st_intervals = load_st_intervals()
store = BacktestRunStore(get_settings().paths.result_dir)

rows = []
for window, (start, end) in WINDOWS.items():
    for mode in ("v3", "v2"):
        for positions in range(3, 11):
            for seed in SEEDS:
                params = dict(
                    max_positions=positions, stop_loss=11.0, big_drop=0.0,
                    shadow_exit=True, seed=seed, exclude_st=True,
                    white_trim=(mode == "v3"), readd_on_signal=(mode == "v3"),
                    **SHADOW,
                )
                t0 = time.time()
                result = run_b1_gate_backtest(
                    bars, amv, b1, st_intervals=st_intervals,
                    start=start, end=end, **params,
                )
                m = result["metrics"]
                dates, values = result["dates"], result["values"]
                if mode == "v3":
                    record = store.create("b1-gate", {
                        "grid": "white-trim-v3", "variant": window,
                        "max_positions": positions, "seed": seed,
                        "start_date": str(dates[0]), "end_date": str(dates[-1]),
                        "universe": "b1-panel(no-J)",
                    })
                    store.save_success(record, {
                        "metrics": m,
                        "equity_curve": [{"trade_date": str(d), "value": round(float(v), 2)}
                                         for d, v in zip(dates[::20], values[::20])],
                        "trades": [],
                        "meta": {"grid": "white-trim-v3", "window": window,
                                 "positions": positions, "seed": seed, "params": params,
                                 "readd_count": result.get("readd_count", 0)},
                    })
                rows.append({
                    "window": window, "mode": mode, "positions": positions, "seed": seed,
                    "total": m["total_return"], "cagr": m["cagr"], "mdd": m["max_drawdown"],
                    "sharpe": m["sharpe"], "trades": m["trade_count"], "win": m["win_rate"],
                    "readd": result.get("readd_count", 0), "seconds": round(time.time() - t0, 1),
                })
                print(f"{window:6s} {mode} pos={positions:2d} seed={seed:4d} "
                      f"cagr={m['cagr']*100:6.2f}% mdd={m['max_drawdown']*100:7.2f}% "
                      f"readd={result.get('readd_count', 0):3d} {time.time()-t0:4.1f}s", flush=True)

frame = pd.DataFrame(rows)
frame.to_csv(Path.home() / "private" / "workspace" / "white_trim_raw.csv", index=False)
agg = frame.groupby(["window", "mode", "positions"]).agg(
    total=("total", "mean"), cagr=("cagr", "mean"), mdd=("mdd", "mean"),
    sharpe=("sharpe", "mean"), win=("win", "mean"), trades=("trades", "mean"),
    readd=("readd", "mean"),
).reset_index()
agg.to_csv(Path.home() / "private" / "workspace" / "white_trim_agg.csv", index=False)
print(agg.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
