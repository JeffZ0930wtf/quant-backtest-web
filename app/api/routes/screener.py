from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.assets.normalization import normalize_stock_code
from app.core.config import Settings
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.market.history import MarketHistoryService
from app.market.scope import MarketScope
from app.screener.engine import ScreenerEngine
from app.screener.models import ScreenerRequest, ScreenerResponse


router = APIRouter(prefix="/screener", tags=["screener"])


@router.post("/run", response_model=ScreenerResponse)
def run_screener(request: Request, body: ScreenerRequest) -> object:
    if body.universe.type != "manual":
        return JSONResponse(status_code=400, content={"detail": "Universe type all_a is not supported in phase B"})

    try:
        assets = [normalize_stock_code(code) for code in body.universe.codes]
        settings: Settings = request.app.state.settings
        store = MarketDataStore(settings.paths.data_dir)
        history_service = MarketHistoryService(DuckDBMarketData(store))
        market_data = history_service.query(MarketScope(assets=assets, end_date=body.trade_date))
        return ScreenerEngine().run(body, market_data)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
