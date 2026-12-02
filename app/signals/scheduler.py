"""Scheduler wiring for the daily 0AMV signal job.

Disabled by default (``[scheduler] enabled = false`` in ``config/settings.toml``)
because a background job that writes state is surprising in tests and in the
CLI.  ``scripts/serve.py --scheduler`` flips it on for the long-running server.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from loguru import logger

from app.core.config import Settings
from app.signals.service import run_daily

JOB_ID = "daily-amv-signal"


def run_daily_signal_job(settings: Settings | None = None) -> dict[str, Any]:
    """Compute and persist today's signal; safe to call by hand or by cron."""
    record = run_daily(settings=settings)
    logger.info(
        "每日信号 {} 仓位={} 动作={} 数据最新={}",
        record["as_of"],
        record["position"]["in_position"],
        record["action"],
        record["data"]["fresh"],
    )
    return record


def build_scheduler(settings: Settings) -> Any:
    """Create (but do not start) the AsyncIO scheduler with the daily job."""
    from apscheduler.schedulers.asyncio import AsyncIOScheduler
    from apscheduler.triggers.cron import CronTrigger

    scheduler = AsyncIOScheduler(timezone=settings.scheduler.timezone)
    scheduler.add_job(
        run_daily_signal_job,
        CronTrigger(
            day_of_week="mon-fri",
            hour=15,
            minute=10,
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
    """Start the scheduler when enabled; returns the instance (or ``None``).

    幂等：已经在跑就直接返回，避免设置页反复点「保存」时抛
    ``SchedulerAlreadyRunningError``。
    """
    global _SCHEDULER
    if not settings.scheduler.enabled:
        logger.info("定时任务未启用（[scheduler] enabled = false）")
        return None
    if _SCHEDULER is not None and getattr(_SCHEDULER, "running", False):
        return _SCHEDULER
    scheduler = build_scheduler(settings)
    scheduler.start()
    _SCHEDULER = scheduler
    logger.info("定时任务已启动：每交易日 15:10 生成 0AMV 信号（{}）", settings.scheduler.timezone)
    return scheduler


def stop_scheduler(scheduler: Any | None = None) -> None:
    global _SCHEDULER
    target = scheduler if scheduler is not None else _SCHEDULER
    if target is None:
        return
    try:
        target.shutdown(wait=False)
    except Exception:  # pragma: no cover - best effort shutdown
        logger.debug("关闭定时任务时出错", exc_info=True)
    finally:
        _SCHEDULER = None


def scheduler_snapshot() -> dict[str, Any]:
    """Cheap introspection for the status endpoint / smoke tests."""
    if _SCHEDULER is None:
        return {"running": False, "job_id": JOB_ID, "cron": "mon-fri 15:10"}
    jobs = []
    for job in _SCHEDULER.get_jobs():
        jobs.append(
            {
                "id": job.id,
                "next_run": job.next_run_time.isoformat() if job.next_run_time else None,
            }
        )
    return {"running": bool(_SCHEDULER.running), "job_id": JOB_ID, "cron": "mon-fri 15:10", "jobs": jobs}
