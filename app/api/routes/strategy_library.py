"""Read and edit DecisionStrategy sources in the root strategies directory."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from app.strategy_runtime import catalog, loader
from app.strategy_runtime.template import generate_strategy_template


router = APIRouter(tags=["backtest"])


class StrategySourceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str


class StrategyCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str
    source: str


class ValidateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str
    key: str | None = None
    label: str | None = None
    params: dict[str, Any] | None = None


@router.get("/strategies")
def strategies_list() -> dict[str, Any]:
    return {"strategies": catalog.list_strategies()}


@router.post("/strategies")
def strategies_create(body: StrategyCreateIn) -> Any:
    try:
        path = loader.strategy_path(body.key)
        if path.exists():
            return JSONResponse(status_code=409, content={"detail": "Strategy key already exists"})
        info = loader.save_source(body.key, body.source)
    except loader.StrategyRetiredError as exc:
        return JSONResponse(status_code=410, content={"detail": str(exc)})
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    return JSONResponse(status_code=201, content={"ok": True, "strategy": info})


@router.post("/strategies/validate")
def strategies_validate(body: ValidateIn) -> Any:
    try:
        return loader.validate_source_request(
            body.source,
            key=body.key,
            label=body.label,
            params=body.params,
        )
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})


@router.get("/strategies/template/source")
def strategies_template(key: str = Query(...)) -> Any:
    try:
        return {"key": loader._validated_key(key), "source": generate_strategy_template(key)}
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})


@router.get("/strategies/{key}")
def strategies_read(key: str) -> Any:
    try:
        source = loader.read_source(key)
    except loader.StrategyRetiredError as exc:
        return JSONResponse(status_code=410, content={"detail": str(exc)})
    except loader.StrategyNotFoundError as exc:
        return JSONResponse(status_code=404, content={"detail": str(exc)})
    return {"key": loader.canonical_key(key), "source": source}


@router.put("/strategies/{key}")
def strategies_save(key: str, body: StrategySourceIn) -> Any:
    try:
        info = loader.save_source(key, body.source)
    except loader.StrategyRetiredError as exc:
        return JSONResponse(status_code=410, content={"detail": str(exc)})
    except loader.StrategyNotFoundError as exc:
        return JSONResponse(status_code=404, content={"detail": str(exc)})
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    return {"ok": True, "strategy": info}


@router.delete("/strategies/{key}")
def strategies_delete(key: str) -> JSONResponse:
    try:
        loader.delete_source(key)
    except loader.StrategyRetiredError as exc:
        return JSONResponse(status_code=410, content={"detail": str(exc)})
    except loader.StrategyNotFoundError as exc:
        return JSONResponse(status_code=404, content={"detail": str(exc)})
    except loader.StrategySourceError as exc:
        return JSONResponse(status_code=410, content={"detail": str(exc)})
    return JSONResponse(status_code=200, content={"ok": True, "deleted": key})

