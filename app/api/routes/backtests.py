from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.backtest.runs import BacktestRunStore
from app.core.config import Settings


router = APIRouter(prefix="/backtests", tags=["backtests"])


@router.get("")
def list_backtests(request: Request) -> list[dict[str, object]]:
    settings: Settings = request.app.state.settings
    store = BacktestRunStore(settings.paths.result_dir)
    return [item.to_dict() for item in store.list()]


@router.get("/{backtest_id}")
def get_backtest(backtest_id: str, request: Request) -> dict[str, object]:
    settings: Settings = request.app.state.settings
    store = BacktestRunStore(settings.paths.result_dir)
    try:
        return store.get(backtest_id).to_dict()
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Backtest run not found: {backtest_id}",
        ) from exc
