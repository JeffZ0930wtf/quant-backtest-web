from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.screener.jobs import start_screen_job
from app.screener.plans import ScreenPlanNotFoundError, ScreenPlanStore, ScreenPlanValidationError
from app.screener.requests import validate_screen_request
from app.screener.workflow import load_screen_result


router = APIRouter(tags=["screen"])


class ScreenPlanCreateBody(BaseModel):
    name: str
    mode: str
    request: dict[str, Any]
    plan_id: str | None = None


class ScreenPlanRunBody(BaseModel):
    revision: str | None = None
    as_of: str | None = Field(default=None, pattern=r"^\d{8}$")


def _store(request: Request) -> ScreenPlanStore:
    return ScreenPlanStore(request.app.state.settings.paths.result_dir)


@router.get("/screen/plans")
def list_screen_plans(request: Request) -> dict[str, Any]:
    return {"plans": [plan.to_dict() for plan in _store(request).list()]}


@router.post("/screen/plans")
def save_screen_plan(body: ScreenPlanCreateBody, request: Request) -> Any:
    if body.mode == "factor":
        return JSONResponse(status_code=410, content={"detail": "因子筛选方案已退役；历史筛选结果仍可读取。"})
    try:
        plan = _store(request).save(name=body.name, mode=body.mode, request=body.request, plan_id=body.plan_id)
    except ScreenPlanNotFoundError as exc:
        return JSONResponse(status_code=404, content={"detail": str(exc)})
    except ScreenPlanValidationError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    return {"plan": plan.to_dict()}


@router.get("/screen/plans/{plan_id}/versions")
def list_screen_plan_versions(plan_id: str, request: Request) -> Any:
    try:
        plans = _store(request).list_versions(plan_id)
    except ScreenPlanNotFoundError as exc:
        return JSONResponse(status_code=404, content={"detail": str(exc)})
    except ScreenPlanValidationError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    return {"versions": [plan.to_dict() for plan in plans]}


@router.get("/screen/plans/{plan_id}")
def get_screen_plan(plan_id: str, request: Request, revision: str | None = None) -> Any:
    try:
        plan = _store(request).get(plan_id, revision=revision)
    except ScreenPlanNotFoundError as exc:
        return JSONResponse(status_code=404, content={"detail": str(exc)})
    except ScreenPlanValidationError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    return {"plan": plan.to_dict()}


@router.post("/screen/plans/{plan_id}/run", status_code=202)
def run_screen_plan(plan_id: str, body: ScreenPlanRunBody, request: Request) -> Any:
    try:
        plan = _store(request).get(plan_id, revision=body.revision)
        if plan.mode == "factor":
            return JSONResponse(status_code=410, content={"detail": "因子筛选方案已退役；历史筛选结果仍可读取。"})
        run_request = dict(plan.request)
        if body.as_of is not None:
            date_key = "as_of" if plan.mode == "expression" else "trade_date"
            run_request[date_key] = body.as_of
        validate_screen_request(plan.mode, run_request)
        launch = start_screen_job(
            request.app.state.settings,
            request.app.state.task_service,
            mode=plan.mode,
            request=run_request,
            plan_id=plan.plan_id,
            revision=plan.revision,
        )
    except ScreenPlanNotFoundError as exc:
        return JSONResponse(status_code=404, content={"detail": str(exc)})
    except (ScreenPlanValidationError, ValueError) as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    return {
        "job_id": launch.job_id,
        "task_id": launch.task_id,
        "screen_id": launch.screen_id,
        "status": "queued",
    }


@router.get("/screen/results/{screen_id}")
def get_screen_result(screen_id: str, request: Request) -> Any:
    result = load_screen_result(request.app.state.settings, screen_id)
    if result is None:
        return JSONResponse(status_code=404, content={"detail": f"没有这个选股结果：{screen_id}"})
    return result
