"""网格：1~10 个标的 × 10 个种子 × 是否启用「高位巨量长影线减半」，止损 11%，入场不含 J<13。"""
import statistics as st
import time
from pathlib import Path

import pandas as pd

from app.strategy.amv import DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH, load_amv_series
from app.strategy.b1_gate import load_st_intervals, prepare_bars, run_b1_gate_backtest

SEEDS = [1, 3, 7, 11, 23, 42, 77, 123, 999, 2024]
data_dir = Path("data")
panel = pd.read_parquet("data/screen/b1_daily_noj.parquet")
b1: dict = {}
for date, group in panel.groupby("trade_date", sort=False):
    b1[str(date)] = sorted(
        ((str(c), float(s)) for c, s in zip(group["code"], group["score"])),
        key=lambda item: (-item[1], item[0]),
    )
codes = sorted({c for pairs in b1.values() for c, _ in pairs})
print("panel days", len(b1), "codes", len(codes), flush=True)

bars = {}
started = time.time()
for i, code in enumerate(codes):
    path = data_dir / "stock" / "daily" / f"code={code}" / "data.parquet"
    if not path.exists():
        continue
    prepared = prepare_bars(pd.read_parquet(path))
    if prepared is not None:
        bars[code] = prepared
    if i % 2000 == 0:
        print(f"  bars {i}/{len(codes)} {time.time() - started:.0f}s", flush=True)
print("bars", len(bars), f"{time.time() - started:.0f}s", flush=True)

amv = load_amv_series(DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH)
st_intervals = load_st_intervals()

records = []
for shadow in (True, False):
    for positions in range(1, 11):
        for seed in SEEDS:
            result = run_b1_gate_backtest(
                bars,
                amv,
                b1,
                max_positions=positions,
                stop_loss=11.0,
                shadow_exit=shadow,
                exclude_st=True,
                st_intervals=st_intervals,
                seed=seed,
            )
            m = result["metrics"]
            breakdown = result["exit_breakdown"]
            records.append(
                {
                    "shadow": "on" if shadow else "off",
                    "positions": positions,
                    "seed": seed,
                    "total": float(m["total_return"]) * 100,
                    "cagr": float(m["cagr"]) * 100,
                    "mdd": float(m["max_drawdown"]) * 100,
                    "sharpe": float(m["sharpe"]),
                    "calmar": float(m["calmar"]),
                    "trades": int(len(result["trades"])),
                    "win": float(m.get("win_rate", 0)) * 100,
                    "shadow_bear": int(breakdown.get("shadow_bear", 0)),
                    "shadow_bull": int(breakdown.get("shadow_bull", 0)),
                }
            )
        subset = [r for r in records if r["shadow"] == ("on" if shadow else "off") and r["positions"] == positions]
        print(
            f"{subset[0]['shadow']:3s} pos={positions:2d} "
            f"均值收益 {st.mean(r['total'] for r in subset):8.1f}% 中位 {st.median(r['total'] for r in subset):8.1f}% "
            f"均值年化 {st.mean(r['cagr'] for r in subset):6.2f}% 均值回撤 {st.mean(r['mdd'] for r in subset):7.1f}% "
            f"均值SR {st.mean(r['sharpe'] for r in subset):5.2f} 减半次数 {sum(r['shadow_bear'] + r['shadow_bull'] for r in subset):3d}",
            flush=True,
        )

frame = pd.DataFrame(records)
frame.to_csv("results/grid_shadow_positions.csv", index=False)

summary = (
    frame.groupby(["shadow", "positions"])
    .agg(
        total_mean=("total", "mean"),
        total_median=("total", "median"),
        cagr_mean=("cagr", "mean"),
        mdd_mean=("mdd", "mean"),
        sharpe_mean=("sharpe", "mean"),
        trades_mean=("trades", "mean"),
        win_mean=("win", "mean"),
        half_events=("shadow_bear", "sum"),
    )
    .round(2)
)
summary.to_csv("results/grid_shadow_summary.csv")
print(summary.to_string())
print("saved results/grid_shadow_positions.csv / grid_shadow_summary.csv")
