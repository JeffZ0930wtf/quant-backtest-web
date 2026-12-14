"""Retired factor execution routes; expression screening remains at /screen/run."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter(prefix="/screener", tags=["screener"])
factors_router = APIRouter(prefix="/factors", tags=["factors"])


_DETAIL = "因子筛选已退役；请使用表达式选股 /screen/run。历史筛选结果仍可读取。"


@factors_router.get("")
def factor_discovery() -> JSONResponse:
    return JSONResponse(status_code=410, content={"detail": _DETAIL})


@router.post("/run")
def run_screener() -> JSONResponse:
    return JSONResponse(status_code=410, content={"detail": _DETAIL})


@factors_router.post("/preview")
def preview_factors() -> JSONResponse:
    return JSONResponse(status_code=410, content={"detail": _DETAIL})
