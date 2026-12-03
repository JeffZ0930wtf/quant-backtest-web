"""网格 v2：3~10 只 × 三档出场（关闭/窄判定/宽判定）× 5 个种子，全部写入回测记录库。"""

import time
from pathlib import Path

import pandas as pd

from app.backtest.runs import BacktestRunStore
from app.core.config import get_settings
from app.strategy.amv import DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH, load_amv_series
from app.strategy.b1_gate import load_st_intervals, prepare_bars, run_b1_gate_backtest

SEEDS = [1, 3, 7, 11, 42]
VARIANTS = {
    "off": None,
    "narrow": dict(shadow_vol_mult=2.0, shadow_range_min=6.0, shadow_shadow_min=2.0,
                   shadow_body_ratio=0.45, shadow_high_ratio=0.97),
    "wide": dict(shadow_vol_mult=1.6, shadow_range_min=4.0, shadow_shadow_min=1.5,
                 shadow_body_ratio=0.55, shadow_high_ratio=0.95),
}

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
for code in codes:
    path = data_dir / "stock" / "daily" / f"code={code}" / "data.parquet"
    if not path.exists():
        continue
    prepared = prepare_bars(pd.read_parquet(path))
    if prepared is not None:
        bars[code] = prepared
print("bars", len(bars), f"{time.time() - started:.0f}s", flush=True)

amv = load_amv_series(DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH)
st_intervals = load_st_intervals()
settings = get_settings()
store = BacktestRunStore(settings.paths.result_dir)

rows = []
for name, criteria in VARIANTS.items():
    for positions in range(3, 11):
        for seed in SEEDS:
            params = dict(
                max_positions=positions,
                stop_loss=11.0,
                big_drop=0.0,
                shadow_exit=criteria is not None,
                seed=seed,
                exclude_st=True,
            )
            if criteria:
                params.update(criteria)
            t0 = time.time()
            result = run_b1_gate_backtest(
                bars,
                amv,
                b1,
                st_intervals=st_intervals,
                **params,
            )
            m = result["metrics"]
            dates = result["dates"]
            values = result["values"]
            curve = [
                {"trade_date": str(d), "value": round(float(v), 2)}
                for d, v in zip(dates[::5], values[::5])
            ]
            payload = {
                "metrics": m,
                "equity_curve": curve,
                "trades": [],
                "meta": {
                    "grid": "shadow-v2",
                    "variant": name,
                    "positions": positions,
                    "seed": seed,
                    "params": params,
                    "exit_breakdown": result["exit_breakdown"],
                    "distinct_codes": result["distinct_codes"],
                },
            }
            record = store.create(
                "b1-gate",
                {
                    "grid": "shadow-v2",
                    "variant": name,
                    "max_positions": positions,
                    "seed": seed,
                    "start_date": str(dates[0]),
                    "end_date": str(dates[-1]),
                    "universe": "b1-panel(no-J)",
                },
            )
            store.save_success(record, payload)
            rows.append(
                {
                    "variant": name,
                    "positions": positions,
                    "seed": seed,
                    "total": m["total_return"],
                    "cagr": m["cagr"],
                    "mdd": m["max_drawdown"],
                    "sharpe": m["sharpe"],
                    "trades": m["trade_count"],
                    "win": m["win_rate"],
                    "exit": result["exit_breakdown"],
                    "backtest_id": record.backtest_id,
                    "seconds": round(time.time() - t0, 1),
                }
            )
            print(
                f"{name:6s} pos={positions:2d} seed={seed:5d} cagr={m['cagr']*100:6.2f}% "
                f"mdd={m['max_drawdown']*100:7.2f}% trades={m['trade_count']:3d} "
                f"{time.time() - t0:4.1f}s",
                flush=True,
            )

frame = pd.DataFrame(rows)
frame.to_csv(Path.home() / "private" / "workspace" / "grid_v2.csv", index=False, encoding="utf-8")
agg = (
    frame.groupby(["variant", "positions"])
    .agg(
        cagr=("cagr", "mean"),
        mdd=("mdd", "mean"),
        sharpe=("sharpe", "mean"),
        win=("win", "mean"),
        trades=("trades", "mean"),
    )
    .reset_index()
)
agg.to_csv(Path.home() / "private" / "workspace" / "grid_v2_agg.csv", index=False, encoding="utf-8")
print(agg.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
