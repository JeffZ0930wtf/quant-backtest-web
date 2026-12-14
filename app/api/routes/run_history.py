from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.backtest.execution import get_backtest_execution_service
from app.backtest.commands import ExecutionError
from app.backtest.replay import ReplayService
from app.backtest.results import BacktestCompareService, HistoryError, validate_backtest_id
from app.backtest.runs import BacktestRunStore
from app.core.config import Settings


router = APIRouter(prefix="/backtests", tags=["backtests"])


class CompareRequest(BaseModel):
    backtest_ids: list[str] = Field(min_length=2, max_length=5)
    compact: bool = False

    @field_validator("backtest_ids")
    @classmethod
    def validate_ids(cls, values: list[str]) -> list[str]:
        try:
            return [validate_backtest_id(value) for value in values]
        except HistoryError as exc:
            raise ValueError(exc.detail["message"]) from exc

    @model_validator(mode="after")
    def require_distinct_ids(self) -> "CompareRequest":
        if len(set(self.backtest_ids)) != len(self.backtest_ids):
            raise ValueError("Backtest identifiers must be distinct")
        return self


class ReplayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    check_only: bool = False
    background: bool = False
    submission_id: str | None = None
    allow_data_change: bool = False
    allow_source_change: bool = False

    @field_validator("submission_id")
    @classmethod
    def validate_submission_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            return str(UUID(value))
        except (TypeError, ValueError, AttributeError):
            raise ValueError("submission_id must be a UUID") from None

    @model_validator(mode="after")
    def validate_submission_mode(self) -> "ReplayRequest":
        if self.background and self.check_only:
            raise ValueError("check_only cannot be submitted in the background")
        if self.submission_id is not None and not self.background:
            raise ValueError("submission_id requires background=true")
        return self


class RunAnnotation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    favorite: bool
    note: str = Field(max_length=500)


@router.put("/{backtest_id}/annotation")
def annotate_backtest(backtest_id: str, body: RunAnnotation, request: Request) -> dict[str, Any]:
    store = BacktestRunStore(request.app.state.settings.paths.result_dir)
    try:
        return store.annotate(backtest_id, **body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid backtest identifier") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Backtest run not found") from exc


@router.get("")
def list_backtests(request: Request, workspace: bool = False) -> list[dict[str, object]]:
    settings: Settings = request.app.state.settings
    store = BacktestRunStore(settings.paths.result_dir)
    if workspace:
        return store.workspace_list()
    return [item.to_dict() for item in store.list()]


@router.post("/compare")
def compare_backtests(body: CompareRequest, request: Request) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    try:
        return BacktestCompareService(settings).compare(body.backtest_ids, compact=body.compact)
    except HistoryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post("/{backtest_id}/replay")
def replay_backtest(backtest_id: str, body: ReplayRequest, request: Request) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    service = ReplayService(
        settings,
        request.app.state.task_service,
        execution_service=get_backtest_execution_service(request.app),
    )
    try:
        if body.check_only:
            return service.inspect(backtest_id)
        if body.background:
            task = service.submit(
                backtest_id,
                allow_data_change=body.allow_data_change,
                allow_source_change=body.allow_source_change,
                submission_id=body.submission_id,
            )
            receipt: dict[str, Any] = {"task_id": task.task_id, "status": task.status}
            reference = task.result_ref or task.legacy_ref
            if isinstance(reference, dict) and reference.get("kind") == "backtest":
                receipt["backtest_id"] = reference["id"]
            return JSONResponse(status_code=202, content=receipt)
        return service.run(
            backtest_id,
            allow_data_change=body.allow_data_change,
            allow_source_change=body.allow_source_change,
        )
    except HistoryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    except ExecutionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.response_body) from exc


@router.get("/{backtest_id}")
def get_backtest(backtest_id: str, request: Request, workspace: bool = False) -> dict[str, object]:
    settings: Settings = request.app.state.settings
    store = BacktestRunStore(settings.paths.result_dir)
    try:
        record = store.get(backtest_id).to_dict()
        if workspace:
            # The UI consumes the exact replay request and trade rows, not the audit trail.
            snapshot = record.get("request_snapshot") or {}
            for key in ("inputs", "data_provenance", "scope"):
                snapshot.pop(key, None)
            payload = (record.get("result") or {}).get("payload") or {}
            for key in ("data_provenance", "orders", "account_snapshots", "assets"):
                payload.pop(key, None)
        return record
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Backtest run not found: {backtest_id}",
        ) from exc
