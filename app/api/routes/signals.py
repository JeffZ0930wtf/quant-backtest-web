from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.core.config import Settings
from app.signals.service import (
    compute_signal,
    latest_signal,
    list_signals,
    load_signal,
    read_ledger,
    run_daily,
    write_ledger,
)


router = APIRouter(prefix="/signals", tags=["signals"])


class SignalRunRequest(BaseModel):
    as_of: str | None = None
    price_code: str | None = None
    params: dict[str, object] | None = None
    persist: bool = True


class LedgerRequest(BaseModel):
    in_position: bool = False
    entry_date: str | None = None
    entry_price: float | None = None
    note: str = Field(default="", max_length=500)


@router.get("/latest", response_model=None)
def signals_latest(request: Request) -> dict[str, object] | JSONResponse:
    settings: Settings = request.app.state.settings
    record = latest_signal(settings)
    if record is None:
        return JSONResponse(
            status_code=404,
            content={"detail": "还没有信号记录，先 POST /signals/run 生成一次。"},
        )
    return record


@router.post("/run", response_model=None)
def signals_run(request: Request, body: SignalRunRequest) -> dict[str, object] | JSONResponse:
    settings: Settings = request.app.state.settings
    kwargs: dict[str, object] = {"params": body.params}
    if body.price_code:
        kwargs["price_code"] = body.price_code
    try:
        if body.persist:
            record = run_daily(body.as_of, settings=settings, **kwargs)  # type: ignore[arg-type]
        else:
            record = compute_signal(body.as_of, settings=settings, **kwargs)  # type: ignore[arg-type]
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    except FileNotFoundError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    return record


@router.get("/history")
def signals_history(request: Request, limit: int = 40) -> dict[str, object]:
    settings: Settings = request.app.state.settings
    entries = list_signals(limit=limit, settings=settings)
    return {"count": len(entries), "signals": entries}


@router.get("/ledger")
def signals_ledger(request: Request) -> dict[str, object]:
    settings: Settings = request.app.state.settings
    ledger = read_ledger(settings)
    latest = latest_signal(settings)
    model = None
    if latest is not None:
        model = {
            "as_of": latest["as_of"],
            "in_position": latest["position"]["in_position"],
            "entry_date": latest["position"]["entry_date"],
            "entry_price": latest["position"]["entry_price"],
        }
    return {"ledger": ledger, "model": model}


@router.put("/ledger")
def signals_ledger_update(request: Request, body: LedgerRequest) -> dict[str, object]:
    settings: Settings = request.app.state.settings
    record = write_ledger(body.model_dump(), settings)
    return {"ledger": record}


@router.get("/{as_of}", response_model=None)
def signals_by_date(request: Request, as_of: str) -> dict[str, object] | JSONResponse:
    settings: Settings = request.app.state.settings
    record = load_signal(as_of, settings)
    if record is None:
        return JSONResponse(
            status_code=404, content={"detail": f"{as_of} 没有已保存的信号记录。"}
        )
    return record
