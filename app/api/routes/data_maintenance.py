from __future__ import annotations

from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings
from app.data.maintenance import (
    MaintenanceRequest,
    MaintenanceOverlapError,
    MaintenanceTaskContext,
    MaintenanceValidationError,
    create_maintenance_task,
    acquire_maintenance_root,
    load_maintenance_result,
    read_maintenance_operation,
    release_maintenance_root,
    run_maintenance,
    validate_maintenance_request,
)
from app.data.providers.tushare_provider import TushareProvider
from app.data.storage.parquet_store import MarketDataStore
from app.tasks.service import TaskService


router = APIRouter(prefix="/data/maintenance", tags=["data-maintenance"])


class MaintenanceRequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str
    workflow: str
    options: dict[str, Any] = Field(default_factory=dict)
    scope: dict[str, Any] | None = None

    def to_request(self) -> MaintenanceRequest:
        return MaintenanceRequest(
            kind=self.kind,
            workflow=self.workflow,
            options=self.options,
            scope=self.scope,
        )


@router.post("/jobs", status_code=202)
def create_maintenance_job(
    body: MaintenanceRequestBody,
    request: Request,
    background_tasks: BackgroundTasks,
) -> JSONResponse:
    settings: Settings = request.app.state.settings
    maintenance_request = body.to_request()
    try:
        maintenance_request = validate_maintenance_request(maintenance_request)
    except MaintenanceValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    store = getattr(request.app.state, "data_store", None)
    if store is None:
        store = MarketDataStore(settings.paths.data_dir)
    try:
        lease = acquire_maintenance_root(store)
    except MaintenanceOverlapError as exc:
        raise HTTPException(status_code=409, detail="A data maintenance job is already active for this data root") from exc

    try:
        task_service: TaskService = request.app.state.task_service
        handle = create_maintenance_task(settings, maintenance_request, service=task_service)
    except Exception as exc:
        release_maintenance_root(lease)
        raise HTTPException(status_code=500, detail="Maintenance job could not be queued") from exc

    provider = getattr(request.app.state, "data_provider", None)
    if provider is None:
        provider = getattr(request.app.state, "provider", None)
    background_tasks.add_task(
        _run_background,
        settings,
        maintenance_request,
        handle.context,
        provider,
        store,
        lease,
    )
    return JSONResponse(
        status_code=202,
        content={
            "task_id": handle.context.task_id,
            "maintenance_id": handle.context.maintenance_id,
            "status": "queued",
        },
    )


@router.get("/runs/{maintenance_id}")
def get_maintenance_run(maintenance_id: str, request: Request) -> Any:
    settings: Settings = request.app.state.settings
    try:
        result = load_maintenance_result(settings, maintenance_id)
    except MaintenanceValidationError as exc:
        raise HTTPException(status_code=400, detail="Invalid maintenance identifier") from exc
    if result is not None:
        return result.to_dict()

    try:
        operation = read_maintenance_operation(settings, maintenance_id)
    except MaintenanceValidationError as exc:
        raise HTTPException(status_code=400, detail="Invalid maintenance identifier") from exc
    if operation is None:
        raise HTTPException(status_code=404, detail="Maintenance run not found")
    try:
        task = request.app.state.task_service.get(operation["task_id"])
    except Exception as exc:
        raise HTTPException(status_code=404, detail="Maintenance task not found") from exc
    if task.status in {"queued", "running"}:
        return JSONResponse(
            status_code=202,
            content={
                "maintenance_id": maintenance_id,
                "task_id": task.task_id,
                "status": task.status,
            },
        )
    return JSONResponse(status_code=500, content={"detail": "Maintenance result is unavailable"})


def _run_background(
    settings: Settings,
    maintenance_request: MaintenanceRequest,
    task: MaintenanceTaskContext,
    provider: object | None,
    store: MarketDataStore,
    lease: object,
) -> None:
    try:
        run_maintenance(
            settings,
            maintenance_request,
            task=task,
            provider=provider,
            store=store,
        )
    except Exception:
        try:
            task.service.fail(task.task_id, RuntimeError("Maintenance operation failed"))
        except Exception:
            pass
    finally:
        release_maintenance_root(lease)
