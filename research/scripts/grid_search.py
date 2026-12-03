"""In-process grid search: load market data once, then loop backtests."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from app.core.config import get_settings
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.market.history import MarketHistoryService
from app.market.scope import AdjustMode, AssetRef, AssetType, MarketScope
from app.screener.b1_panel import load_b1_panel
from app.strategy.amv import load_amv_series
from app.strategy.b1_gate import load_st_intervals, prepare_bars, run_b1_gate_backtest

SEEDS = [1, 3, 7, 11, 23, 42, 77, 123, 999, 2024]


def load_all_bars(data_dir: str, start: str, end: str):
    base = Path(data_dir) / "stock" / "daily"
    codes = []
    for child in sorted(base.glob("code=*")):
        if (child / "data.parquet").exists():
            code = child.name.split("=", 1)[1]
            if code.endswith(".BJ"):
                continue
            codes.append(code)
    assets = [AssetRef(asset_type=AssetType.STOCK, code=code) for code in codes]
    scope = MarketScope(assets=assets, start_date=start, end_date=end, adjust=AdjustMode.HFQ)
    settings = get_settings()
    store = MarketDataStore(settings.paths.data_dir)
    frames = MarketHistoryService(DuckDBMarketData(store)).query(scope)
    bars = {}
    for key, frame in frames.items():
        bare = key.split(":", 1)[1] if ":" in key else key
        prepared = prepare_bars(frame)
        if prepared is not None:
            bars[bare] = prepared
    return bars, codes


def trade_stats(trades):
    """trades 是 DataFrame（列含 ret），返回胜率与单笔均值。"""
    try:
        rets = trades["ret"].astype(float)
    except Exception:
        return None, None
    if len(rets) == 0:
        return None, None
    return float((rets > 0).mean()), float(rets.mean())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--start", default="20161104")
    parser.add_argument("--end", default="20261201")
    parser.add_argument("--stage", choices=["stop", "pos"], default="stop")
    parser.add_argument("--stops", default="5,7.5,10,12.5,15,17.5,20")
    parser.add_argument("--positions", default="1,2,3,4,5,6,7,8,9,10")
    parser.add_argument("--seeds", default=",".join(str(s) for s in SEEDS))
    parser.add_argument("--fixed-stop", type=float, default=10.0)
    parser.add_argument("--fixed-stops", default="", help="逗号分隔，给了就逐个跑（阶段2用）")
    parser.add_argument("--fixed-positions", type=int, default=3)
    parser.add_argument("--out", required=True)
    parser.add_argument("--limit-runs", type=int, default=0)
    args = parser.parse_args()

    settings = get_settings()
    data_dir = args.data_dir or str(settings.paths.data_dir)
    t0 = time.time()
    print("[load] reading bars %s~%s ..." % (args.start, args.end), flush=True)
    bars, codes = load_all_bars(data_dir, args.start, args.end)
    b1 = load_b1_panel(data_dir)
    amv = load_amv_series()
    st = load_st_intervals()
    print(
        "[load] %d bars / %d dirs, b1 days %d, %.1fs" % (len(bars), len(codes), len(b1), time.time() - t0),
        flush=True,
    )

    stops = [float(x) for x in args.stops.split(",") if x.strip()]
    positions = [int(x) for x in args.positions.split(",") if x.strip()]
    seeds = [int(x) for x in args.seeds.split(",") if x.strip()]

    runs = []
    if args.stage == "stop":
        for stop in stops:
            for seed in seeds:
                runs.append((stop, args.fixed_positions, seed))
    else:
        fixed = [float(x) for x in args.fixed_stops.split(",") if x.strip()] or [args.fixed_stop]
        for stop in fixed:
            for pos in positions:
                for seed in seeds:
                    runs.append((stop, pos, seed))
    if args.limit_runs:
        runs = runs[: args.limit_runs]

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    with out.open("w", encoding="utf-8") as fh:
        for index, (stop, pos, seed) in enumerate(runs, start=1):
            t1 = time.time()
            result = run_b1_gate_backtest(
                bars,
                amv,
                b1,
                start=args.start,
                end=args.end,
                max_positions=pos,
                hold_days=999,
                stop_loss=stop,
                exclude_st=True,
                st_intervals=st,
                seed=seed,
            )
            metrics = result["metrics"]
            win_rate, avg_ret = trade_stats(result["trades"])
            record = {
                "stage": args.stage,
                "stop_loss": stop,
                "max_positions": pos,
                "seed": seed,
                "total_return": metrics.get("total_return"),
                "cagr": metrics.get("cagr"),
                "max_drawdown": metrics.get("max_drawdown"),
                "sharpe": metrics.get("sharpe"),
                "calmar": metrics.get("calmar"),
                "volatility": metrics.get("volatility"),
                "exposure": metrics.get("exposure"),
                "trade_count": metrics.get("trade_count"),
                "win_rate": win_rate,
                "avg_trade_return": avg_ret,
                "exit_breakdown": result.get("exit_breakdown"),
                "seconds": round(time.time() - t1, 2),
            }
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            fh.flush()
            elapsed = time.time() - started
            eta = elapsed / index * (len(runs) - index)
            print(
                "[%d/%d] stop=%s pos=%s seed=%s cagr=%.4f mdd=%.4f sr=%.3f %ss eta=%.1fmin"
                % (
                    index,
                    len(runs),
                    stop,
                    pos,
                    seed,
                    record["cagr"],
                    record["max_drawdown"],
                    record["sharpe"],
                    record["seconds"],
                    eta / 60,
                ),
                flush=True,
            )
    print("[done] %d runs, %.1f min -> %s" % (len(runs), (time.time() - started) / 60, out), flush=True)


if __name__ == "__main__":
    main()
