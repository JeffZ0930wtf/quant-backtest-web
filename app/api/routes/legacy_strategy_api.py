from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.backtest.commands import ExecutionError, RunCommand
from app.backtest.execution import get_backtest_execution_service
from app.market.scope import MarketScope
from app.strategy_runtime import catalog


router = APIRouter(prefix="/strategy", tags=["strategy"])


class StrategyRunRequest(BaseModel):
    strategy_name: str
    scope: MarketScope
    params: dict[str, object] | None = None


@router.get("")
def strategy_list() -> dict[str, object]:
    return {"strategies": catalog.list_strategies()}


@router.get("/list")
def strategy_list_alias() -> list[dict[str, object]]:
    return catalog.list_strategies()


@router.get("/{strategy_name}/parameters")
def strategy_parameters(strategy_name: str) -> object:
    try:
        return {"strategy_name": strategy_name, "parameters": catalog.get_strategy_parameters(strategy_name)}
    except ValueError as exc:
        return JSONResponse(status_code=404, content={"detail": str(exc)})


@router.post("/run")
def strategy_run(request: Request, body: StrategyRunRequest) -> object:
    command = RunCommand(
        entry="legacy_strategy",
        payload=body.model_dump(mode="json"),
        persist=True,
    )
    try:
        outcome = get_backtest_execution_service(request.app).run(command)
    except ExecutionError as exc:
        return JSONResponse(status_code=exc.status_code, content=exc.response_body)
    if outcome.backtest_id is not None:
        return {"backtest_id": outcome.backtest_id, **outcome.payload}
    return outcome.payload

