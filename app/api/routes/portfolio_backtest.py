from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.assets.normalization import normalize_stock_code
from app.backtest.runs import BacktestRunStatus, BacktestRunStore
from app.core.config import Settings
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.market.history import MarketHistoryService
from app.market.scope import MarketScope
from app.portfolio_backtest.engine import PortfolioBacktestEngine
from app.portfolio_backtest.models import PortfolioBacktestRequest


router = APIRouter(prefix="/portfolio-backtest", tags=["portfolio-backtest"])


@router.post("/run")
def portfolio_backtest_run(request: Request, body: PortfolioBacktestRequest) -> object:
    settings: Settings = request.app.state.settings
    run_store = BacktestRunStore(settings.paths.result_dir)
    run_record = run_store.create(body.strategy_name, body.model_dump(mode="json"))
    try:
        store = MarketDataStore(settings.paths.data_dir)
        history_service = MarketHistoryService(DuckDBMarketData(store))
        assets = [normalize_stock_code(code) for code in body.universe.codes]
        if body.universe.type != "manual":
            msg = "Universe type all_a is not supported in phase D"
            raise ValueError(msg)
        market_data = history_service.query(
            MarketScope(
                assets=assets,
                start_date=None,
                end_date=body.scope.end_date,
                frequency=body.scope.frequency,
                adjust=body.scope.adjust,
            )
        )
        result = PortfolioBacktestEngine().run(body, market_data)
    except ValueError as exc:
        failed = run_store.save_failure(run_record, exc)
        return JSONResponse(status_code=400, content={"detail": str(exc), "backtest_id": failed.backtest_id})
    except Exception as exc:
        failed = run_store.save_failure(run_record, exc)
        return JSONResponse(status_code=500, content={"detail": str(exc), "backtest_id": failed.backtest_id})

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
