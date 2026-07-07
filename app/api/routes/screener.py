from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import Field

from app.core.config import Settings
from app.data.daily_basic import DailyBasicService, DailyBasicSnapshot
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.factors.engine import FactorEngine
from app.factors.models import FactorRequest
from app.market.history import MarketHistoryService
from app.market.scope import AssetRef, MarketScope
from app.screener.engine import ScreenerEngine
from app.screener.models import ScreenerRequest, ScreenerResponse
from app.universe.models import UniverseDefinition
from app.universe.service import UniverseService


router = APIRouter(prefix="/screener", tags=["screener"])
factors_router = APIRouter(prefix="/factors", tags=["factors"])
DAILY_BASIC_FACTOR_IDS = {"total_mv", "circ_mv", "turnover_rate", "pe", "pb", "ps"}


class FactorPreviewRequest(ScreenerRequest):
    limit: int = Field(default=100, ge=1, le=500)


@router.post("/run", response_model=ScreenerResponse)
def run_screener(request: Request, body: ScreenerRequest) -> object:
    try:
        settings: Settings = request.app.state.settings
        store = MarketDataStore(settings.paths.data_dir)
        market_data_reader = DuckDBMarketData(store)
        universe_result = UniverseService(market_data_reader).resolve(
            UniverseDefinition.model_validate(body.universe.model_dump()),
            trade_date=body.trade_date,
        )
        history_service = MarketHistoryService(DuckDBMarketData(store))
        market_data = history_service.query(MarketScope(assets=universe_result.assets, end_date=body.trade_date))
        daily_basic = _load_daily_basic_if_needed(market_data_reader, universe_result.assets, body.trade_date, body.factors)
        normalized_body = body.model_copy(
            update={
                "universe": body.universe.model_copy(
                    update={"type": "manual", "codes": [asset.code for asset in universe_result.assets]}
                )
            }
        )
        response = ScreenerEngine().run(normalized_body, market_data, daily_basic_data=daily_basic.data)
        response.warnings = [*daily_basic.warnings, *response.warnings]
        response.warnings.extend(universe_result.warnings)
        response.universe_count = universe_result.raw_count
        return response
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})


@factors_router.post("/preview")
def preview_factors(request: Request, body: FactorPreviewRequest) -> object:
    try:
        settings: Settings = request.app.state.settings
        store = MarketDataStore(settings.paths.data_dir)
        market_data_reader = DuckDBMarketData(store)
        universe_result = UniverseService(market_data_reader).resolve(
            UniverseDefinition.model_validate(body.universe.model_dump()),
            trade_date=body.trade_date,
        )
        history_service = MarketHistoryService(market_data_reader)
        market_data = history_service.query(MarketScope(assets=universe_result.assets, end_date=body.trade_date))
        daily_basic = _load_daily_basic_if_needed(market_data_reader, universe_result.assets, body.trade_date, body.factors)
        result = FactorEngine().calculate(
            trade_date=body.trade_date,
            assets=universe_result.assets,
            factor_requests=body.factors,
            market_data=market_data,
            daily_basic_data=daily_basic.data,
        )
        fields = sorted({field for row in result.rows for field in row.fields})
        rows = [
            {"asset": row.asset.model_dump(mode="json"), "fields": row.fields}
            for row in result.rows[: body.limit]
        ]
        return {
            "trade_date": body.trade_date,
            "universe_count": universe_result.raw_count,
            "row_count": len(result.rows),
            "returned_count": len(rows),
            "fields": fields,
            "rows": rows,
            "warnings": [*universe_result.warnings, *daily_basic.warnings, *result.warnings],
        }
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})


def _load_daily_basic_if_needed(
    market_data_reader: DuckDBMarketData,
    assets: list[AssetRef],
    trade_date: str,
    factor_requests: list[FactorRequest],
) -> DailyBasicSnapshot:
    fields = sorted({request.id for request in factor_requests if request.id in DAILY_BASIC_FACTOR_IDS})
    if not fields:
        return DailyBasicSnapshot()
    snapshot = DailyBasicService(market_data_reader).load_for_assets(
        assets=assets,
        trade_date=trade_date,
        fields=fields,
    )
    data = {asset.key: snapshot.data.get(asset.key, {}) for asset in assets}
    return DailyBasicSnapshot(data=data, warnings=snapshot.warnings)
