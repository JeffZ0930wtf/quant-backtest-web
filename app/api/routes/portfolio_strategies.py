from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

from app.assets.normalization import normalize_stock_code
from app.backtest.runs import BacktestRunStatus, BacktestRunStore
from app.core.config import Settings
from app.data.preparation import DataPreparationService
from app.data.providers.tushare_provider import TushareProvider
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.market.history import MarketHistoryService
from app.market.scope import AdjustMode, DateText, Frequency, MarketScope
from app.portfolio_backtest.engine import PortfolioBacktestEngine
from app.portfolio_backtest.models import PortfolioBacktestRequest
from app.portfolio_strategies.attribution import calculate_asset_contributions
from app.portfolio_strategies.base import PortfolioStrategyDefinition
from app.portfolio_strategies.registry import get_portfolio_strategy, list_portfolio_strategies


router = APIRouter(prefix="/portfolio-strategies", tags=["portfolio-strategies"])


class PortfolioStrategyRunRequest(BaseModel):
    strategy_name: str = Field(min_length=1)
    start_date: DateText
    end_date: DateText

    @model_validator(mode="after")
    def validate_date_range(self) -> "PortfolioStrategyRunRequest":
        if self.start_date > self.end_date:
            msg = "start_date must be earlier than or equal to end_date."
            raise ValueError(msg)
        return self


@router.get("")
def portfolio_strategies() -> list[dict[str, str]]:
    return [
        strategy.public_metadata()
        for strategy in list_portfolio_strategies()
        if strategy.status != "disabled"
    ]


@router.post("/run")
def run_portfolio_strategy(request: Request, body: PortfolioStrategyRunRequest) -> object:
    try:
        strategy = get_portfolio_strategy(body.strategy_name)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    definition = strategy.build()
    settings: Settings = request.app.state.settings
    run_store = BacktestRunStore(settings.paths.result_dir)
    data_start_date = _subtract_days(body.start_date, definition.warmup_days)
    scope = _scope_for_definition(definition, start_date=body.start_date, end_date=body.end_date)
    data_scope = _scope_for_definition(definition, start_date=data_start_date, end_date=body.end_date)
    run_record = run_store.create(
        definition.name,
        {
            "strategy_name": definition.name,
            "start_date": body.start_date,
            "end_date": body.end_date,
            "data_start_date": data_start_date,
            "frequency": definition.frequency,
            "adjust": definition.adjust,
        },
    )

    try:
        store = MarketDataStore(settings.paths.data_dir)
        _prepare_market_data(settings, store, data_scope)
        market_data = MarketHistoryService(DuckDBMarketData(store)).query(data_scope)
        portfolio_request = _portfolio_request_from_definition(definition, scope)
        result = PortfolioBacktestEngine().run(portfolio_request, market_data)
        attribution = calculate_asset_contributions(result.trades, result.positions)
        payload = {
            **result.payload,
            "strategy_name": definition.name,
            "strategy_display_name": definition.display_name,
            "strategy_definition": definition.to_snapshot(),
            "start_date": body.start_date,
            "end_date": body.end_date,
            "data_start_date": data_start_date,
            "frequency": definition.frequency,
            "adjust": definition.adjust,
        }
        result = replace(
            result,
            payload=payload,
            warnings=[*result.warnings, *_dedupe_new(result.warnings, attribution.warnings)],
            asset_contributions=attribution.asset_contributions,
            best_asset=attribution.best_asset,
            worst_asset=attribution.worst_asset,
        )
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


def _scope_for_definition(
    definition: PortfolioStrategyDefinition,
    *,
    start_date: str,
    end_date: str,
) -> MarketScope:
    return MarketScope(
        assets=[normalize_stock_code(code) for code in definition.universe.codes],
        start_date=start_date,
        end_date=end_date,
        frequency=Frequency(definition.frequency),
        adjust=AdjustMode(definition.adjust),
    )


def _portfolio_request_from_definition(
    definition: PortfolioStrategyDefinition,
    scope: MarketScope,
) -> PortfolioBacktestRequest:
    return PortfolioBacktestRequest(
        strategy_name=definition.name,
        scope=scope,
        universe=definition.universe,
        indicators=definition.indicators,
        factor_requests=definition.factor_requests,
        screening_rules=definition.screening_rules,
        ranking_rules=definition.ranking_rules,
        position_limits=definition.position_limits,
    )


def _prepare_market_data(settings: Settings, store: MarketDataStore, scope: MarketScope) -> None:
    service = DataPreparationService(provider=TushareProvider(settings.tushare.token), store=store)
    results = service.prepare(scope)
    failed = [item for item in results.values() if item.status != "ready"]
    if failed:
        details = "; ".join(f"{item.asset.key}: {item.message}" for item in failed)
        msg = f"Market data preparation failed: {details}"
        raise ValueError(msg)


def _subtract_days(date_text: str, days: int) -> str:
    return (datetime.strptime(date_text, "%Y%m%d") - timedelta(days=days)).strftime("%Y%m%d")


def _dedupe_new(existing: list[str], incoming: list[str]) -> list[str]:
    return [item for item in incoming if item not in existing]
