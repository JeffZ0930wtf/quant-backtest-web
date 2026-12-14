#!/usr/bin/env python
"""同步全 A 日线，按代码范围抓取，保留原始 Tushare vol/amount。"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import get_settings
from app.data.maintenance import MaintenanceRequest, run_maintenance
from app.data.storage.parquet_store import MarketDataStore


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="同步全 A 日线")
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--start", default=None, help="YYYYMMDD，默认取本地 trade_cal 首日")
    parser.add_argument("--end", default=None)
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 只（0=全部）")
    parser.add_argument("--codes", default="", help="逗号分隔的 ts_code 列表")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--only-missing", action="store_true", help="跳过已有 parquet 的标的")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--rate", type=float, default=3.0, help="每秒请求数（tushare 单接口 200/分钟）")
    args = parser.parse_args(argv)
    settings = get_settings().model_copy(deep=True)
    configured = Path(settings.paths.data_dir).expanduser()
    if not configured.is_absolute():
        configured = ROOT / configured
    data_dir = Path(args.data_dir).expanduser().resolve() if args.data_dir is not None else configured.resolve()
    settings.paths.data_dir = data_dir
    store = MarketDataStore(data_dir)

    codes = [value.strip() for value in args.codes.split(",") if value.strip()]
    result = run_maintenance(
        settings,
        MaintenanceRequest(
            kind="full_history",
            workflow="stock_history",
            options={
                "start": args.start,
                "end": args.end,
                "codes": codes,
                "limit": args.limit,
                "workers": args.workers,
                "only_missing": args.only_missing,
                "overwrite": args.overwrite,
                "rate": args.rate,
            },
        ),
        store=store,
    )
    payload = result.legacy_payload or {}
    elapsed = float(payload.get("elapsed_sec", 0.0))
    print(
        f"完成：ok={payload.get('ok', 0)} empty={payload.get('empty', 0)} "
        f"fail={payload.get('failed', 0)} · 共 {payload.get('rows', 0)} 行 · "
        f"用时 {elapsed / 60:.1f} 分钟"
    )
    failures = payload.get("failures", [])
    if failures:
        print("失败清单（前 20 条）：")
        for line in failures[:20]:
            print("  " + line)
        print(f"完整清单写入 {payload.get('failure_file')}")
    if result.status == "failed" and result.errors and result.errors[0]["code"] == "FileNotFoundError":
        raise SystemExit("缺少 data/universe/stock_basic.parquet，请先跑 scripts/ingestion/build_universe.py")
    if payload.get("fatal"):
        print("同步失败：任务中断")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
