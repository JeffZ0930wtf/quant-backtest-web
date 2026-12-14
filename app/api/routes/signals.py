"""Read-only legacy signal history API; signal calculation is retired."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.core.config import PROJECT_ROOT, Settings
from app.signals.history import latest_signal, list_signals, load_signal, load_signal_run, read_ledger, signal_paths

router = APIRouter(prefix="/signals", tags=["signals"])


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _binding(settings: Settings) -> Any:
    root = settings.paths.result_dir
    if not root.is_absolute():
        root = PROJECT_ROOT / root
    try:
        value = json.loads((root / "state" / "signal-configuration.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


@router.get("/latest", response_model=None)
def signals_latest(request: Request) -> dict[str, Any] | JSONResponse:
    record = latest_signal(_settings(request))
    if record is None:
        return JSONResponse(status_code=404, content={"detail": "没有已保存的信号记录。"})
    return record


@router.get("/configuration")
def signals_configuration(request: Request) -> dict[str, Any]:
    return {"binding": _binding(_settings(request))}


@router.put("/configuration")
def signals_configuration_update() -> JSONResponse:
    return JSONResponse(status_code=410, content={"detail": "每日信号绑定已退役；不会再计算或调度信号。"})


@router.post("/run")
def signals_run() -> JSONResponse:
    return JSONResponse(status_code=410, content={"detail": "每日信号计算已退役；历史记录仍可读取。"})


@router.get("/history")
def signals_history(request: Request, limit: int = 40) -> dict[str, Any]:
    entries = list_signals(limit=limit, settings=_settings(request))
    return {"count": len(entries), "signals": entries}


@router.get("/ledger")
def signals_ledger(request: Request) -> dict[str, Any]:
    settings = _settings(request)
    latest = latest_signal(settings)
    position = latest.get("position") if isinstance(latest, dict) else None
    model = None
    if isinstance(position, dict):
        model = {
            "as_of": latest.get("as_of"),
            "in_position": position.get("in_position"),
            "entry_date": position.get("entry_date"),
            "entry_price": position.get("entry_price"),
        }
    return {"ledger": read_ledger(settings), "model": model}


@router.put("/ledger")
def signals_ledger_update() -> JSONResponse:
    return JSONResponse(status_code=410, content={"detail": "手工信号台账更新已退役；既有台账仍可读取。"})


@router.get("/runs/{signal_run_id}", response_model=None)
def signals_run_by_id(signal_run_id: str, request: Request) -> dict[str, Any] | JSONResponse:
    record = load_signal_run(signal_run_id, _settings(request))
    if record is None:
        return JSONResponse(status_code=404, content={"detail": "Signal run not found"})
    return record


@router.get("/{as_of}", response_model=None)
def signals_by_date(as_of: str, request: Request) -> dict[str, Any] | JSONResponse:
    record = load_signal(as_of, _settings(request))
    if record is None:
        return JSONResponse(status_code=404, content={"detail": f"{as_of} 没有已保存的信号记录。"})
    return record
