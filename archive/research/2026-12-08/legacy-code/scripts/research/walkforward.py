"""CLI: walk-forward validation for the 0AMV strategy.

Example
-------
    python scripts/research/walkforward.py
    python scripts/research/walkforward.py --objective calmar --train-days 504 --test-days 126
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from _project_paths import project_root_for_script  # noqa: E402

ROOT = project_root_for_script(__file__)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.backtest.walkforward import (  # noqa: E402
    DEFAULT_GRID,
    folds_frame,
    run_walkforward,
)
from app.strategy.amv import load_amv_series, load_price_frame  # noqa: E402


def _fmt(value: float | None, digits: int = 2, percent: bool = True) -> str:
    if value is None:
        return "-"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "-"
    if percent:
        return f"{number * 100:+.{digits}f}%"
    return f"{number:.{digits}f}"


def main() -> int:
    parser = argparse.ArgumentParser(description="0AMV walk-forward")
    parser.add_argument("--price-code", default="etf512100_qfq")
    parser.add_argument("--objective", default="calmar", help="选参目标：calmar/cagr/sharpe")
    parser.add_argument("--train-days", type=int, default=756)
    parser.add_argument("--test-days", type=int, default=252)
    parser.add_argument("--step-days", type=int, default=0, help="0 = 等于 test-days（不重叠）")
    parser.add_argument("--start", default="", help="起始日期，如 2016-11-04")
    parser.add_argument("--end", default="", help="结束日期，如 2026-11-30")
    parser.add_argument("--out", default="results/walkforward_amv.csv")
    args = parser.parse_args()

    amv = load_amv_series()
    px = load_price_frame(args.price_code)
    if args.start:
        px = px.loc[args.start :]
    if args.end:
        px = px.loc[: args.end]

    result = run_walkforward(
        px,
        amv,
        grid=DEFAULT_GRID,
        objective=args.objective,
        train_days=args.train_days,
        test_days=args.test_days,
        step_days=args.step_days or None,
    )

    table = folds_frame(result)
    out_path = ROOT / args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(out_path, index=False, encoding="utf-8-sig")

    summary_path = out_path.with_suffix(".json")
    summary_path.write_text(
        json.dumps(result.to_dict(), ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )

    oos = result.oos_metrics
    fixed = result.fixed_metrics
    print("=" * 78)
    print(f"walk-forward  {result.config['start_date']} ~ {result.config['end_date']}")
    print(
        f"折数 {result.config['folds']} · 每折网格 {result.config['grid_size']} 组 · "
        f"训练 {result.config['train_days']} 日 / 测试 {result.config['test_days']} 日 · 目标 {args.objective}"
    )
    print("-" * 78)
    print("每折：训练窗 选出的参数 → 测试窗表现")
    for row in table.itertuples():
        chosen = json.dumps(row.chosen, ensure_ascii=False)
        print(
            f"  #{row.fold}  {row.test_start}~{row.test_end}  {chosen:<28} "
            f"OOS {_fmt(row.test_cagr)} / 回撤 {_fmt(row.test_max_drawdown)} "
            f"/ SR {row.test_sharpe:.2f} / {row.test_trades} 笔"
        )
    print("-" * 78)
    print(
        f"样本外拼接   年化 {_fmt(oos.get('cagr'))} · 回撤 {_fmt(oos.get('max_drawdown'))} · "
        f"SR {float(oos.get('sharpe') or 0):.2f} · Calmar {float(oos.get('calmar') or 0):.2f} · "
        f"总收益 {_fmt(oos.get('total_return'))}"
    )
    print(
        f"固定参数对照 年化 {_fmt(fixed.get('cagr'))} · 回撤 {_fmt(fixed.get('max_drawdown'))} · "
        f"SR {float(fixed.get('sharpe') or 0):.2f} · Calmar {float(fixed.get('calmar') or 0):.2f} · "
        f"总收益 {_fmt(fixed.get('total_return'))}"
    )
    print(f"差值（滚动选参 - 固定） {_fmt(result.to_dict()['delta_cagr'])}")
    print("-" * 78)
    for key, counts in result.selection.items():
        ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        print(f"被选次数 {key}: " + "，".join(f"{name}×{count}" for name, count in ordered))
    print("=" * 78)
    print(f"明细已写入 {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
