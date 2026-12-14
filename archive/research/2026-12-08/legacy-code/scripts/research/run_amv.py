"""Run the golden 0AMV backtest from the command line and print JSON.

Usage:
    python scripts/research/run_amv.py
    python scripts/research/run_amv.py --peak-stop 0.04 --ma-window 10

The JSON payload contains the full CONTRACT §4 metrics block plus the first and
last five round-trip trades.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from _project_paths import project_root_for_script  # noqa: E402

ROOT = project_root_for_script(__file__)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.strategy.amv import (  # noqa: E402
    DEFAULT_AMV_PATH,
    DEFAULT_CALENDAR_PATH,
    DEFAULT_PRICE_CODE,
    AmvStrategy,
    _date_text,
    load_amv_series,
    load_price_frame,
    run_amv_backtest,
    summarize_run,
)


def _round(value: float, digits: int = 6) -> float:
    return round(float(value), digits)


def _trade_row(row: dict[str, object]) -> dict[str, object]:
    return {
        "entry_date": _date_text(row["entry_date"]),
        "entry_px": _round(float(row["entry_px"]), 4),
        "entry_why": str(row["entry_why"]),
        "exit_date": _date_text(row["exit_date"]),
        "exit_px": _round(float(row["exit_px"]), 4),
        "exit_why": str(row["exit_why"]),
        "ret": _round(float(row["ret"]), 6),
    }


def build_payload(args: argparse.Namespace) -> dict[str, object]:
    px = load_price_frame(args.price_code)
    if args.start:
        px = px[px.index >= args.start]
    if args.end:
        px = px[px.index <= args.end]
    amv = load_amv_series(args.amv_path, args.calendar_path)
    nav, held, trades = run_amv_backtest(
        px,
        amv,
        entry_threshold=args.entry_threshold,
        entry_floor=args.entry_floor,
        peak_stop=args.peak_stop,
        ma_window=args.ma_window,
        amv_stop=args.amv_stop,
        cost_bps=args.cost_bps,
    )
    metrics = summarize_run(nav, held, trades, initial_cash=args.initial_cash)
    rows = trades.to_dict("records")
    parameters = {
        "price_code": args.price_code,
        "entry_threshold": args.entry_threshold,
        "entry_floor": args.entry_floor,
        "peak_stop": args.peak_stop,
        "ma_window": args.ma_window,
        "amv_stop": args.amv_stop,
        "cost_bps": args.cost_bps,
        "initial_cash": args.initial_cash,
    }
    return {
        "strategy": "amv-0amv",
        "parameters": parameters,
        "price_rows": int(len(px)),
        "price_start": _date_text(px.index[0]),
        "price_end": _date_text(px.index[-1]),
        "metrics": {key: (round(value, 6) if isinstance(value, float) else value) for key, value in metrics.items()},
        "trade_count": int(len(trades)),
        "trades": {
            "first5": [_trade_row(row) for row in rows[:5]],
            "last5": [_trade_row(row) for row in rows[-5:]] if rows else [],
        },
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    defaults = AmvStrategy.parameter_defaults()
    parser = argparse.ArgumentParser(description="0AMV golden backtest (512100.SH, 2016-11-04~2026-11-30).")
    parser.add_argument("--price-code", default=defaults["price_code"])
    parser.add_argument("--entry-threshold", type=float, default=defaults["entry_threshold"])
    parser.add_argument("--entry-floor", type=float, default=defaults["entry_floor"])
    parser.add_argument("--peak-stop", type=float, default=defaults["peak_stop"])
    parser.add_argument("--ma-window", type=int, default=defaults["ma_window"])
    parser.add_argument("--amv-stop", type=float, default=defaults["amv_stop"])
    parser.add_argument("--cost-bps", type=float, default=defaults["cost_bps"])
    parser.add_argument("--initial-cash", type=float, default=defaults["initial_cash"])
    parser.add_argument("--amv-path", default=DEFAULT_AMV_PATH)
    parser.add_argument("--calendar-path", default=DEFAULT_CALENDAR_PATH)
    parser.add_argument("--start", default=None, help="YYYY-MM-DD, inclusive")
    parser.add_argument("--end", default=None, help="YYYY-MM-DD, inclusive")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    payload = build_payload(parse_args(argv))
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
