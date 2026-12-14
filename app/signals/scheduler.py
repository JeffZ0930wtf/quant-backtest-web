"""Weekday data-only maintenance scheduler."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from loguru import logger

from app.core.config import Settings, get_settings
from app.data.maintenance import load_maintenance_result
from app.tasks.service import TaskService

JOB_ID = "daily-data-update"
CRON_TEXT = "mon-fri 18:30"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
_TASK_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
_MAINTENANCE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")


def _verified_daily_update_handoff(settings: Settings, path: Path) -> dict[str, str] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or set(payload) != {"task_id", "maintenance_id"}:
            return None
        task_id = payload["task_id"]
        maintenance_id = payload["maintenance_id"]
        if (not isinstance(task_id, str) or not _TASK_ID_PATTERN.fullmatch(task_id) or
                not isinstance(maintenance_id, str) or not _MAINTENANCE_ID_PATTERN.fullmatch(maintenance_id)):
            return None

        task = TaskService(settings.paths.result_dir).get(task_id)
        expected_ref = {"kind": "data_update", "id": maintenance_id}
        request = task.input_snapshot.get("request") if isinstance(task.input_snapshot, dict) else None
        if (task.kind != "data_update" or task.legacy_ref != expected_ref or
                not isinstance(request, dict) or request.get("kind") != "daily" or
                request.get("workflow") != "daily_update"):
            return None

        result = load_maintenance_result(settings, maintenance_id)
        if (result is None or result.maintenance_id != maintenance_id or
                result.task_id != task_id or result.workflow != "daily_update"):
            return None
        if result.status == "success":
            if task.status != "succeeded" or task.result_ref != expected_ref:
                return None
        elif result.status in {"failed", "partial"}:
            if task.status != "failed":
                return None
        else:
            return None
        return {"task_id": task_id, "maintenance_id": maintenance_id}
    except Exception:
        return None


def run_data_update_job(settings: Settings | None = None) -> dict[str, Any]:
    """补齐本地行情与 AMV 序列；每日计划只做数据更新。"""
    script = PROJECT_ROOT / "scripts" / "ingestion" / "daily_update.py"
    if not script.exists():
        logger.warning("找不到 {}，跳过数据更新", script)
        return {"status": "missing-script", "script": str(script)}
    active_settings = settings or get_settings()
    started = datetime.now()
    with tempfile.TemporaryDirectory(prefix="qbw-daily-update-") as handoff_dir:
        handoff_path = Path(handoff_dir) / "task-handoff.json"
        proc = subprocess.run(
            [sys.executable, str(script), "--task-handoff-file", str(handoff_path)],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=3600,
        )
        handoff = _verified_daily_update_handoff(active_settings, handoff_path) if handoff_path.is_file() else None
    elapsed = (datetime.now() - started).total_seconds()
    tail = "\n".join((proc.stdout or "").strip().splitlines()[-8:])
    logger.info("数据更新结束 rc={} 耗时={:.0f}s\n{}", proc.returncode, elapsed, tail)
    if proc.returncode != 0:
        logger.error("数据更新失败：{}", (proc.stderr or "")[-800:])
    result = {
        "status": "ok" if proc.returncode == 0 else "failed",
        "returncode": proc.returncode,
        "elapsed_sec": round(elapsed, 1),
        "tail": tail,
    }
    if handoff:
        result.update(handoff)
    return result


def build_scheduler(settings: Settings) -> Any:
    """Create the sole weekday 18:30 local-data update job."""
    from apscheduler.schedulers.asyncio import AsyncIOScheduler
    from apscheduler.triggers.cron import CronTrigger

    scheduler = AsyncIOScheduler(timezone=settings.scheduler.timezone)
    scheduler.add_job(
        run_data_update_job,
        CronTrigger(
            day_of_week="mon-fri",
            hour=18,
            minute=30,
            timezone=settings.scheduler.timezone,
        ),
        id=JOB_ID,
        kwargs={"settings": settings},
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
        max_instances=1,
    )
    return scheduler


_SCHEDULER: Any | None = None


def start_scheduler(settings: Settings) -> Any | None:
    """Start the data-update scheduler when enabled."""
    global _SCHEDULER
    if not settings.scheduler.enabled:
        logger.info("定时数据更新未启用（[scheduler] enabled = false）")
        return None
    if _SCHEDULER is not None and getattr(_SCHEDULER, "running", False):
        return _SCHEDULER
    scheduler = build_scheduler(settings)
    scheduler.start()
    _SCHEDULER = scheduler
    logger.info("工作日 18:30 数据更新任务已启动（{}）", settings.scheduler.timezone)
    return scheduler


def stop_scheduler(scheduler: Any | None = None) -> None:
    global _SCHEDULER
    target = scheduler if scheduler is not None else _SCHEDULER
    if target is None:
        return
    try:
        target.shutdown(wait=False)
    except Exception:  # pragma: no cover - best effort shutdown
        logger.debug("关闭数据更新任务时出错", exc_info=True)
    finally:
        _SCHEDULER = None


def scheduler_snapshot() -> dict[str, Any]:
    """Cheap introspection for settings and smoke tests."""
    if _SCHEDULER is None:
        return {"running": False, "job_id": JOB_ID, "cron": CRON_TEXT, "jobs": []}
    jobs = []
    for job in _SCHEDULER.get_jobs():
        jobs.append({"id": job.id, "next_run": job.next_run_time.isoformat() if job.next_run_time else None})
    return {"running": bool(_SCHEDULER.running), "job_id": JOB_ID, "cron": CRON_TEXT, "jobs": jobs}
