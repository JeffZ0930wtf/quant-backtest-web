from __future__ import annotations

from fastapi import APIRouter, Request

from app.core.config import Settings
from app.data.storage.parquet_store import MarketDataStore


router = APIRouter(prefix="/data", tags=["data"])


@router.get("/status")
def data_status(request: Request) -> dict[str, bool | str]:
    settings: Settings = request.app.state.settings
    store = MarketDataStore(settings.paths.data_dir)

    return {
        "data_dir": settings.paths.data_dir.as_posix(),
        "stock_basic": store.has_stock_basic(),
        "trade_calendar_sse": store.has_trade_calendar("SSE"),
    }
