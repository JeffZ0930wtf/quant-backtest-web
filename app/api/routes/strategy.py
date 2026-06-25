from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.core.config import Settings
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.market.history import MarketHistoryService
from app.market.scope import MarketScope
from app.strategy.registry import get_strategy
from app.strategy.runner import run_strategy


router = APIRouter(prefix="/strategy", tags=["strategy"])


class StrategyRunRequest(BaseModel):
    strategy_name: str
    scope: MarketScope


@router.post("/run")
def strategy_run(request: Request, body: StrategyRunRequest) -> dict[str, object]:
    settings: Settings = request.app.state.settings
    store = MarketDataStore(settings.paths.data_dir)
    history_service = MarketHistoryService(DuckDBMarketData(store))
    try:
        result = run_strategy(get_strategy(body.strategy_name), body.scope, history_service)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result.to_dict()
