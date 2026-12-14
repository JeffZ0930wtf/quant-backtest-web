"""HTTP adapter for the single backtest execution service."""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.backtest.commands import ExecutionError, RunCommand
from app.backtest.execution import get_backtest_execution_service
from app.backtest.run_settings import ExpectedSourceChanged, prepare_run_settings
from app.market.scope import AdjustMode
from app.strategy_runtime.loader import StrategyNotFoundError


router = APIRouter(tags=["backtest"])
_SIGNAL_RUN_ID = re.compile(r"sig_[0-9a-f]{32}\Z", re.ASCII)


class StrategyRefIn(BaseModel):
    model_config = ConfigDict(extra="allow")

    name: str | None = None
    source: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    universe: list[str] = Field(default_factory=list, max_length=8000)


class BacktestRunIn(BaseModel):
    model_config = ConfigDict(extra="allow")

    strategy: StrategyRefIn | None = None
    universe: list[str] = Field(default_factory=list, max_length=8000)
    start_date: str | None = None
    end_date: str | None = None
    initial_cash: float = 1_000_000.0
    adjust: AdjustMode = AdjustMode.QFQ
    execution_policy: dict[str, Any] | None = None
    engine_overrides: dict[str, Any] | None = None
    expected_source_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    persist: bool = True
    background: bool = False
    submission_id: UUID | None = None
    configuration_id: str | None = None
    revision: str | None = None
    allow_source_drift: bool = False
    signal_run_id: str | None = Field(default=None, strict=True, pattern=r"^sig_[0-9a-f]{32}$")

    @field_validator("signal_run_id")
    @classmethod
    def validate_signal_run_id(cls, value: str | None) -> str | None:
        if value is not None and not _SIGNAL_RUN_ID.fullmatch(value):
            raise ValueError("signal_run_id is invalid")
        return value

    @model_validator(mode="after")
    def require_strategy_without_configuration(self) -> "BacktestRunIn":
        if self.configuration_id is None and self.strategy is None:
            raise ValueError("strategy is required unless configuration_id is supplied")
        if self.background and not self.persist:
            raise ValueError("background backtests require persist=true")
        if self.submission_id is not None and not self.background:
            raise ValueError("submission_id requires background=true")
        if self.execution_policy is not None and self.engine_overrides is not None:
            raise ValueError("execution_policy and engine_overrides are mutually exclusive")
        return self


def _submission_receipt(task: Any) -> dict[str, Any]:
    receipt: dict[str, Any] = {"task_id": task.task_id, "status": task.status}
    for reference in (task.result_ref, task.legacy_ref):
        if isinstance(reference, dict) and reference.get("kind") == "backtest":
            receipt["backtest_id"] = reference["id"]
            break
    return receipt


@router.post("/backtest/prepare")
def backtest_prepare(request: Request, body: BacktestRunIn) -> Any:
    payload = body.model_dump(
        mode="json",
        exclude={"configuration_id", "revision", "allow_source_drift", "signal_run_id", "background", "submission_id"},
    )
    try:
        return prepare_run_settings(payload, request.app.state.settings).preview()
    except ExpectedSourceChanged:
        return JSONResponse(
            status_code=409,
            content={"detail": "The strategy source changed after preview", "code": "strategy_source_changed"},
        )
    except StrategyNotFoundError as exc:
        return JSONResponse(status_code=404, content={"detail": str(exc)})
    except (TypeError, ValueError) as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})


@router.post("/backtest/run")
def backtest_run(request: Request, body: BacktestRunIn) -> Any:
    if body.signal_run_id is not None:
        return JSONResponse(status_code=410, content={"detail": "Signal-linked backtest execution is retired"})
    payload = body.model_dump(
        mode="json",
        exclude={
            "configuration_id", "revision", "allow_source_drift", "signal_run_id",
            "background", "submission_id", "engine_overrides", "expected_source_hash",
        },
    )
    # Omitted new fields must not alter the established request fingerprint.
    for field_name in ("engine_overrides", "expected_source_hash"):
        if field_name in body.model_fields_set:
            payload[field_name] = getattr(body, field_name)
    command = RunCommand(
        entry="unified",
        payload=payload,
        persist=body.persist,
        configuration_id=body.configuration_id,
        revision=body.revision,
        allow_source_drift=body.allow_source_drift,
    )
    service = get_backtest_execution_service(request.app)
    try:
        if body.background:
            task = service.submit(command, submission_id=body.submission_id)
            return JSONResponse(status_code=202, content=_submission_receipt(task))
        outcome = service.run(command)
    except ExecutionError as exc:
        return JSONResponse(status_code=exc.status_code, content=exc.response_body)
    if outcome.backtest_id is not None:
        return {"backtest_id": outcome.backtest_id, **outcome.payload}
    return outcome.payload

