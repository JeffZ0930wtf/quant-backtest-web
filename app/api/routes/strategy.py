from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.backtest.runs import BacktestRunStatus, BacktestRunStore
from app.core.config import Settings
from app.data.availability import DataAvailabilityService
from app.data.preparation import DataPreparationService, PreparedAsset
from app.data.providers.tushare_provider import TushareProvider
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.market.history import MarketHistoryService
from app.market.scope import MarketScope
from app.strategy.registry import get_strategy, get_strategy_parameters, list_strategies
from app.strategy.runner import run_strategy


router = APIRouter(prefix="/strategy", tags=["strategy"])


class StrategyRunRequest(BaseModel):
    strategy_name: str
    scope: MarketScope
    params: dict[str, object] | None = None


@router.get("")
def strategy_list() -> dict[str, object]:
    return {"strategies": list_strategies()}


@router.get("/list")
def strategy_list_alias() -> list[dict[str, object]]:
    """给前端用的别名（返回裸数组，元素含 name/parameters）。"""
    return list_strategies()


@router.get("/{strategy_name}/parameters")
def strategy_parameters(strategy_name: str) -> dict[str, object]:
    try:
        return {"strategy_name": strategy_name, "parameters": get_strategy_parameters(strategy_name)}
    except ValueError as exc:
        return JSONResponse(status_code=404, content={"detail": str(exc)})


@router.post("/run")
def strategy_run(request: Request, body: StrategyRunRequest) -> dict[str, object]:
    settings: Settings = request.app.state.settings
    run_store = BacktestRunStore(settings.paths.result_dir)
    run_record = run_store.create(body.strategy_name, body.scope.model_dump(mode="json"))
    store = MarketDataStore(settings.paths.data_dir)
    history_service = MarketHistoryService(DuckDBMarketData(store))
    try:
        strategy = get_strategy(body.strategy_name, body.params)
        preparation = _prepare_or_use_local(store, settings, body.scope)
        _raise_for_unprepared_assets(preparation)
        result = run_strategy(strategy, body.scope, history_service)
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
    result_dict["payload"]["data_preparation"] = {
        asset_key: item.model_dump(mode="json") for asset_key, item in preparation.items()
    }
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


def create_data_provider(settings: Settings) -> TushareProvider:
    return TushareProvider(settings.tushare.token)


def _prepare_or_use_local(store: MarketDataStore, settings: Settings, scope: MarketScope) -> dict[str, PreparedAsset]:
    """本地已有全部标的的日线时直接用，不再联网补齐。

    原因：数据源（tushare）目前只实现了股票/指数侧接口，ETF 在线补数会抛
    ``Unsupported asset type``；对已经落盘的数据没必要因为它整条回测失败。
    """
    if not all(store.has_daily_bars(asset.asset_type, asset.code) for asset in scope.assets):
        return DataPreparationService(provider=create_data_provider(settings), store=store).prepare(scope)

    availability = DataAvailabilityService(DuckDBMarketData(store))
    results: dict[str, PreparedAsset] = {}
    for asset in scope.assets:
        snapshot = availability.check_asset(asset, scope)
        results[asset.key] = PreparedAsset(
            asset=asset,
            before=snapshot,
            after=snapshot,
            synced=False,
            status="ready",
            message="local data covers requested range",
        )
    return results


def _raise_for_unprepared_assets(preparation: dict[str, PreparedAsset]) -> None:
    failed = [item for item in preparation.values() if item.status != "ready"]
    if not failed:
        return

    details = "; ".join(f"{item.asset.key}: {item.message}" for item in failed)
    msg = f"Data preparation failed for {details}"
    raise ValueError(msg)
