"""Read-only migration endpoints for legacy strategy-configuration records."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.strategy_runtime.catalog import list_strategies
from app.strategy_runtime.legacy_config_reader import (
    HistoricalConfigurationNotFound,
    HistoricalConfigurationReader,
)


router = APIRouter(tags=["strategy-configurations"])


@router.get("/strategy-catalog")
def strategy_catalog() -> dict[str, Any]:
    return {"strategies": list_strategies()}


@router.get("/strategy-configurations")
def strategy_configurations() -> dict[str, Any]:
    return {"configurations": HistoricalConfigurationReader().list()}


@router.post("/strategy-configurations")
async def save_strategy_configuration() -> JSONResponse:
    return JSONResponse(
        status_code=410,
        content={"detail": "Saved strategy configurations are retired; use the active source editor"},
    )


@router.get("/strategy-configurations/{configuration_id}/versions")
def list_strategy_configuration_versions(configuration_id: str) -> Any:
    try:
        versions = HistoricalConfigurationReader().versions(configuration_id)
    except HistoricalConfigurationNotFound as exc:
        return JSONResponse(status_code=404, content={"detail": str(exc)})
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    return {"versions": versions}


@router.get("/strategy-configurations/{configuration_id}")
def get_strategy_configuration(configuration_id: str, revision: str | None = None) -> Any:
    try:
        saved = HistoricalConfigurationReader().get(configuration_id, revision)
    except HistoricalConfigurationNotFound as exc:
        return JSONResponse(status_code=404, content={"detail": str(exc)})
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    return {"configuration": saved}

