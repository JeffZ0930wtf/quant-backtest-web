from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.backtest.runs import BacktestRunStatus, BacktestRunStore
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
    run_store = BacktestRunStore(settings.paths.result_dir)
    run_record = run_store.create(body.strategy_name, body.scope.model_dump(mode="json"))
    store = MarketDataStore(settings.paths.data_dir)
    history_service = MarketHistoryService(DuckDBMarketData(store))
    try:
        result = run_strategy(get_strategy(body.strategy_name), body.scope, history_service)
    except ValueError as exc:
        failed = run_store.save_failure(run_record, exc)
        return JSONResponse(
            status_code=400,
            content={"detail": str(exc), "backtest_id": failed.backtest_id},
        )
    except Exception as exc:
        failed = run_store.save_failure(run_record, exc)
        return JSONResponse(
            status_code=500,
            content={"detail": str(exc), "backtest_id": failed.backtest_id},
        )

    result_dict = result.to_dict()
    saved = run_store.save_success(run_record, result_dict)
    if saved.status is BacktestRunStatus.FAILED:
        return JSONResponse(
            status_code=500,
            content={
                "detail": saved.error["message"] if saved.error else "Failed to serialize result",
                "backtest_id": saved.backtest_id,
            },
        )

    return {"backtest_id": saved.backtest_id, **result_dict}
