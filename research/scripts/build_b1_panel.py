"""生成 B1 选股的逐日名单（``data/screen/b1_daily.parquet``）。

用法::

    python scripts/build_b1_panel.py --data-dir data
    python scripts/build_b1_panel.py --start 20140101 --end 20261231 --ratio 1.0
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.screener.b1_panel import build_b1_panel  # noqa: E402


def _progress(done: int, total: int) -> None:
    print(f"  扫描 {done}/{total}", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 B1 选股逐日名单")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--start", default=None, help="起始日期 YYYYMMDD（含）")
    parser.add_argument("--end", default=None, help="结束日期 YYYYMMDD（含）")
    parser.add_argument("--window", type=int, default=20, help="放量/缩量统计窗口（默认 20）")
    parser.add_argument("--ratio", type=float, default=1.0, help="放量强度下限（默认 1.0）")
    parser.add_argument("--min-days", type=int, default=3, help="上涨/下跌日最少样本数（默认 3）")
    parser.add_argument("--max-codes", type=int, default=None, help="只跑前 N 只（调试用）")
    args = parser.parse_args(argv)

    print("开始生成 B1 名单：", flush=True)
    panel = build_b1_panel(
        args.data_dir,
        start=args.start,
        end=args.end,
        window=args.window,
        ratio=args.ratio,
        min_days=args.min_days,
        max_codes=args.max_codes,
        progress=_progress,
    )
    if len(panel) == 0:
        print("没有命中任何 B1 信号。")
        return 1
    print(
        f"完成：{len(panel)} 行，{panel['trade_date'].nunique()} 个交易日，"
        f"{panel['code'].nunique()} 只股票，区间 {panel['trade_date'].min()} ~ {panel['trade_date'].max()}"
    )
    print(f"文件：{Path(args.data_dir) / 'screen' / 'b1_daily.parquet'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
