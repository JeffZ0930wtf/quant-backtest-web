#!/usr/bin/env python
"""收盘后增量更新：行情 parquet + 0AMV 序列。"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import get_settings
from app.data.maintenance import MaintenanceRequest, run_maintenance
from app.data.storage.parquet_store import MarketDataStore


def _write_task_handoff(path: str | None, *, task_id: str, maintenance_id: str) -> None:
    if not path:
        return
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(
                {"task_id": task_id, "maintenance_id": maintenance_id},
                output,
                ensure_ascii=True,
                separators=(",", ":"),
            )
    except OSError:
        print("无法写入内部维护任务交接", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default=None)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--skip-bars", action="store_true")
    parser.add_argument("--task-handoff-file", default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    settings = get_settings().model_copy(deep=True)
    configured = Path(settings.paths.data_dir).expanduser()
    if not configured.is_absolute():
        configured = ROOT / configured
    data_dir = configured.resolve()
    settings.paths.data_dir = data_dir
    store = MarketDataStore(data_dir)
    result = run_maintenance(
        settings,
        MaintenanceRequest(
            kind="daily",
            workflow="daily_update",
            options={"date": args.date, "force": args.force, "skip_bars": args.skip_bars},
        ),
        store=store,
    )
    if args.task_handoff_file:
        task_id = getattr(result, "task_id", None)
        maintenance_id = getattr(result, "maintenance_id", None)
        if isinstance(task_id, str) and isinstance(maintenance_id, str):
            _write_task_handoff(
                args.task_handoff_file,
                task_id=task_id,
                maintenance_id=maintenance_id,
            )
    payload = result.legacy_payload
    if not isinstance(payload, dict):
        print("日常更新失败")
        return 1
    for key in ("stocks", "index", "etf"):
        for item in payload.get(key, []):
            if key == "stocks":
                print(f"{item['day']} 股票 {item.get('rows', 0)}")
            elif key == "index":
                print(f"{item['day']} 指数 {item.get('files', 0)}")
            else:
                print(f"{item['day']} ETF {item.get('files', 0)}")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if result.status == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
