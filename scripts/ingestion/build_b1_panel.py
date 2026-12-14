"""生成 B1 选股的逐日名单（``data/screen/b1_daily.parquet``）。

用法::

    python scripts/ingestion/build_b1_panel.py --data-dir data
    python scripts/ingestion/build_b1_panel.py --start 20140101 --end 20261231 --ratio 1.5
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from _project_paths import project_root_for_script, resolve_project_relative_path  # noqa: E402

PROJECT_ROOT = project_root_for_script(__file__)
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.screener.b1_panel import B1_DEFAULTS, build_b1_panel, meta_path  # noqa: E402
from app.core.config import get_settings  # noqa: E402


def _progress(done: int, total: int) -> None:
    print(f"  扫描 {done}/{total}", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 B1 选股逐日名单")
    parser.add_argument("--data-dir", default=None, help="数据目录，默认取项目配置")
    parser.add_argument("--start", default=None, help="起始日期 YYYYMMDD（含）")
    parser.add_argument("--end", default=None, help="结束日期 YYYYMMDD（含）")
    parser.add_argument("--window", type=int, default=B1_DEFAULTS["window"], help=f"放量/缩量统计窗口（默认 {B1_DEFAULTS['window']}）")
    parser.add_argument("--ratio", type=float, default=B1_DEFAULTS["ratio"], help=f"上涨日均量 / 下跌日均量下限（默认 {B1_DEFAULTS['ratio']} 倍）")
    parser.add_argument("--min-days", type=int, default=B1_DEFAULTS["min_days"], help=f"上涨/下跌日最少样本数（默认 {B1_DEFAULTS['min_days']}）")
    parser.add_argument("--j-max", type=float, default=B1_DEFAULTS["j_max"], help=f"KDJ J 值上限（默认 {B1_DEFAULTS['j_max']}）")
    parser.add_argument("--pct-min", type=float, default=B1_DEFAULTS["pct_min"], help=f"当日涨跌幅下限（默认 {B1_DEFAULTS['pct_min']}%，含端点）")
    parser.add_argument("--pct-max", type=float, default=B1_DEFAULTS["pct_max"], help=f"当日涨跌幅上限（默认 {B1_DEFAULTS['pct_max']}%，含端点）")
    parser.add_argument("--adjust", choices=("none", "qfq", "hfq"), default="qfq", help="计算价格视图复权方式（默认 qfq）")
    parser.add_argument("--max-codes", type=int, default=None, help="只跑前 N 只（调试用）")
    args = parser.parse_args(argv)
    settings = get_settings()
    data_dir = (
        args.data_dir
        if args.data_dir
        else str(resolve_project_relative_path(settings.paths.data_dir, PROJECT_ROOT))
    )

    print("开始生成 B1 名单：", flush=True)
    panel = build_b1_panel(
        data_dir,
        start=args.start,
        end=args.end,
        window=args.window,
        ratio=args.ratio,
        min_days=args.min_days,
        j_max=args.j_max,
        pct_min=args.pct_min,
        pct_max=args.pct_max,
        adjust=args.adjust,
        max_codes=args.max_codes,
        progress=_progress,
    )
    metadata = json.loads(meta_path(data_dir).read_text(encoding="utf-8"))
    if len(panel) == 0:
        print(
            "构建成功：0 行候选，"
            f"行情覆盖 {metadata.get('coverage_start', '')} ~ {metadata.get('coverage_end', '')}。"
        )
        print(f"文件：{Path(data_dir) / 'screen' / 'b1_daily.parquet'}")
        return 0
    print(
        f"完成：{len(panel)} 行，{panel['trade_date'].nunique()} 个交易日，"
        f"{panel['code'].nunique()} 只股票，区间 {panel['trade_date'].min()} ~ {panel['trade_date'].max()}"
    )
    print(f"行情覆盖：{metadata.get('coverage_start', '')} ~ {metadata.get('coverage_end', '')}；复权：{args.adjust}")
    print(f"文件：{Path(data_dir) / 'screen' / 'b1_daily.parquet'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
