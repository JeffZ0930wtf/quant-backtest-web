from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from app.backtest.commands import ExecutionError
from app.backtest.execution import get_backtest_execution_service
from app.tasks.models import TaskNotFoundError, TaskValidationError


router = APIRouter(prefix="/tasks", tags=["tasks"])


def _task_service(request: Request) -> Any:
    service = getattr(request.app.state, "task_service", None)
    if service is None:
        raise HTTPException(status_code=503, detail="Task service is unavailable")
    return service


@router.get("")
def tasks_list(
    request: Request,
    kind: str | None = None,
    status: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    try:
        records = _task_service(request).list(kind=kind, status=status, limit=limit)
    except TaskValidationError as exc:
        raise HTTPException(status_code=422, detail="Invalid task filters") from exc
    return {"tasks": [record.to_dict() for record in records]}


@router.get("/{task_id}")
def tasks_detail(request: Request, task_id: str) -> dict[str, Any]:
    try:
        record = _task_service(request).get(task_id)
    except TaskNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Task not found") from exc
    except TaskValidationError as exc:
        raise HTTPException(status_code=422, detail="Invalid task identifier") from exc
    return record.to_dict()


@router.post("/{task_id}/cancel")
def tasks_cancel(request: Request, task_id: str) -> JSONResponse:
    try:
        result = get_backtest_execution_service(request.app).cancel(task_id)
    except ExecutionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.response_body) from exc
    status_code = 202 if result.get("cancel_requested") is True else 200
    return JSONResponse(status_code=status_code, content=result)
