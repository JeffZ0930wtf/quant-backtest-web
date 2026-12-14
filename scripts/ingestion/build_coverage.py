"""重建本地行情覆盖索引（``data/_coverage_index.json``）。

用法::

    python scripts/ingestion/build_coverage.py
    python scripts/ingestion/build_coverage.py --asset-type stock --limit 20
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from _project_paths import project_root_for_script, resolve_project_relative_path  # noqa: E402

ROOT = project_root_for_script(__file__)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import get_settings  # noqa: E402
from app.data.coverage_index import CoverageIndex  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="重建本地行情覆盖索引")
    parser.add_argument("--data-dir", default=None, help="数据目录，默认取配置")
    parser.add_argument("--limit", type=int, default=0, help="每类最多打印多少条（0=只打汇总）")
    args = parser.parse_args()

    data_dir = (
        Path(args.data_dir)
        if args.data_dir
        else resolve_project_relative_path(get_settings().paths.data_dir, ROOT)
    )
    index = CoverageIndex(data_dir)
    payload = index.build()
    print(f"数据目录：{data_dir}")
    print(f"索引文件：{index.cache_path}")
    for kind in ("stock", "etf", "index"):
        summary = index.summary(payload, kind)
        print(
            f"[{kind}] 标的 {summary['assets']} 只，K 线合计 {summary['bars']} 根，"
            f"文件 {summary['bytes'] / 1024 / 1024:.1f} MB，区间 {summary['start']} ~ {summary['end']}"
        )
    if args.limit:
        page = index.query(payload, asset_type="stock", limit=args.limit)
        for row in page["rows"]:
            print(f"  {row['code']:<12} {row['start']} ~ {row['end']}  {row['bars']:>5} 根  {row['bytes'] / 1024:.0f} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
