"""Thread launch helpers for expression screening and legacy result reads."""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.core.config import Settings
from app.screener.requests import validate_screen_request
from app.screener.workflow import ScreenTaskContext, ScreenWorkflow, load_screen_result
from app.tasks.models import TaskNotFoundError, TaskValidationError
from app.tasks.service import TaskService


@dataclass(frozen=True)
class ScreenJobLaunch:
    job_id: str
    task_id: str
    screen_id: str


def start_screen_job(
    settings: Settings,
    tasks: TaskService,
    *,
    mode: str,
    request: dict[str, Any],
    plan_id: str | None = None,
    revision: str | None = None,
) -> ScreenJobLaunch:
    if mode != "expression":
        raise ValueError("only expression screening is available")
    parsed = validate_screen_request(mode, request)
    effective_request = parsed.model_dump(mode="json")
    screen_id = f"scr_{uuid.uuid4().hex}"
    record = tasks.create(
        "screen",
        {"mode": mode, "screen_id": screen_id, "as_of": effective_request["as_of"],
         "plan_id": plan_id, "plan_revision": revision},
        legacy_ref={"kind": "screen", "id": screen_id},
    )
    task = ScreenTaskContext(tasks, record.task_id, screen_id)
    workflow = ScreenWorkflow(settings, tasks)

    def _work() -> None:
        try:
            workflow.run(mode, effective_request, task=task, plan_id=plan_id, revision=revision)
        except Exception:
            # Workflow stores a safe terminal task error before re-raising.
            return

    thread = threading.Thread(target=_work, name=f"screen-{record.task_id}", daemon=True)
    try:
        thread.start()
    except Exception as exc:
        try:
            tasks.fail(record.task_id, exc)
        except Exception:
            pass
        raise
    return ScreenJobLaunch(job_id=record.task_id, task_id=record.task_id, screen_id=screen_id)


def legacy_job_snapshot(settings: Settings, tasks: TaskService, job_id: str) -> dict[str, Any] | None:
    try:
        record = tasks.get(job_id)
    except (TaskNotFoundError, TaskValidationError, ValueError):
        return None
    if record.kind != "screen" or record.legacy_ref is None or record.legacy_ref.get("kind") != "screen":
        return None
    mapped = {
        "queued": "running",
        "running": "running",
        "succeeded": "done",
        "failed": "error",
        "interrupted": "error",
    }[record.status]
    now = datetime.now().astimezone()
    start_text = record.started_at or record.created_at
    end_text = record.finished_at
    try:
        started = datetime.fromisoformat(start_text.replace("Z", "+00:00"))
        ended = datetime.fromisoformat(end_text.replace("Z", "+00:00")) if end_text else now
        elapsed_ms = max(0, int((ended - started).total_seconds() * 1000))
    except (TypeError, ValueError):
        elapsed_ms = 0
    done = int(record.progress.get("done", 0))
    total_value = record.progress.get("total")
    total = int(total_value) if isinstance(total_value, int) else None
    snapshot: dict[str, Any] = {
        "job_id": record.task_id,
        "status": mapped,
        "done": done,
        "total": total,
        "progress": round(done / total, 4) if total else 0.0,
        "elapsed_ms": elapsed_ms,
    }
    if mapped == "error":
        snapshot["error"] = (record.error or {}).get("message") or "选股失败"
    if mapped == "done":
        result = load_screen_result(settings, record.legacy_ref["id"])
        if result is not None:
            snapshot["result"] = result["payload"]
    return snapshot