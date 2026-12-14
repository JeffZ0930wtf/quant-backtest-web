"""Retired portfolio backtest endpoint."""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter(prefix="/portfolio-backtest", tags=["portfolio-backtest"])


@router.post("/run")
def portfolio_backtest_run() -> JSONResponse:
    return JSONResponse(status_code=410, content={"detail": "旧 portfolio 回测已退役；请使用 /backtest/run。"})
