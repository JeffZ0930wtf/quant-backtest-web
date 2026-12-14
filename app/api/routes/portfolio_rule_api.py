"""Retired portfolio rule endpoints."""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter(prefix="/portfolio-strategies", tags=["portfolio-strategies"])


@router.get("")
def portfolio_strategies() -> JSONResponse:
    return JSONResponse(status_code=410, content={"detail": "旧 portfolio rule 框架已退役。"})


@router.post("/run")
def run_portfolio_strategy() -> JSONResponse:
    return JSONResponse(status_code=410, content={"detail": "旧 portfolio rule 框架已退役。"})
