from __future__ import annotations

from fastapi import APIRouter, Request

from app.core.config import Settings
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.market.history import MarketHistoryService
from app.market.scope import AssetType, MarketScope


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


@router.get("/history/{asset_type}/{code}")
def history(
    request: Request,
    asset_type: AssetType,
    code: str,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[dict[str, object]]:
    settings: Settings = request.app.state.settings
    store = MarketDataStore(settings.paths.data_dir)
    data = DuckDBMarketData(store).history(
        asset_type=asset_type,
        code=code,
        start_date=start_date,
        end_date=end_date,
    )
    return data.to_dict("records")


@router.post("/history/query")
def history_query(request: Request, scope: MarketScope) -> dict[str, list[dict[str, object]]]:
    settings: Settings = request.app.state.settings
    store = MarketDataStore(settings.paths.data_dir)
    service = MarketHistoryService(DuckDBMarketData(store))

    result = service.query(scope)
    return {asset_key: data.to_dict("records") for asset_key, data in result.items()}
