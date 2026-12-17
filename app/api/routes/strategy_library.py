"""Read and edit DecisionStrategy sources in the root strategies directory."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from app.core.config import get_settings
from app.universe.catalog import catalog as reference_catalog
from app.strategy_runtime import catalog, loader
from app.strategy_runtime.template import new_strategy_draft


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
    strategies = catalog.list_strategies()
    settings = get_settings()
    entries = reference_catalog(Path(settings.project_root) / settings.paths.data_dir)
    choices = {}
    for key, entry in entries.items():
        kind, code = key.split(":", 1)
        if kind not in {"members", "valuation", "sw"}:
            continue
        level = entry["level"] + " · " if kind == "sw" else ""
        choices.setdefault(kind, []).append({"value": code, "label": f"{level}{entry['label']} · {code}"})
    for strategy in strategies:
        for field in strategy.get("ui", {}).get("parameters", {}).values():
            if isinstance(field, dict) and field.get("catalog") in choices:
                field["options"] = sorted(choices[field["catalog"]], key=lambda x: x["label"])
    return {"strategies": strategies}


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
        draft = new_strategy_draft(key)
        return {"key": draft.name, "source": draft.source}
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

