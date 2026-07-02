from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.core.config import Settings
from app.data.preparation import DataPreparationService, PreparedAsset
from app.data.providers.tushare_provider import TushareProvider
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.indicators.calculators import calculate_indicator
from app.indicators.models import ChartDataRequest, ChartDataResponse, IndicatorDefinition, IndicatorResult
from app.indicators.registry import get_indicator_definition, list_indicator_definitions
from app.market.history import MarketHistoryService
from app.market.scope import MarketScope


router = APIRouter(prefix="/chart", tags=["chart"])


@router.get("/indicators")
def chart_indicators() -> list[dict[str, object]]:
    return [definition.model_dump(mode="json") for definition in list_indicator_definitions()]


@router.post("/data", response_model=ChartDataResponse)
def chart_data(request: Request, body: ChartDataRequest) -> object:
    settings: Settings = request.app.state.settings
    store = MarketDataStore(settings.paths.data_dir)
    history_service = MarketHistoryService(DuckDBMarketData(store))
    scope = MarketScope(
        assets=[body.asset],
        start_date=body.start_date,
        end_date=body.end_date,
        frequency=body.frequency,
        adjust=body.adjust,
    )

    try:
        _validate_indicator_requests(body.overlays, "overlay")
        _validate_indicator_requests(body.panes, "pane")
        preparation = DataPreparationService(
            provider=create_data_provider(settings),
            store=store,
        ).prepare(scope)
        _raise_for_unprepared_assets(preparation)
        data = history_service.query(scope)[body.asset.key]
        overlays = _calculate_results(data, body.overlays, "overlay")
        panes = _calculate_results(data, body.panes, "pane")
    except ValueError as exc:
        status_code = 400 if str(exc).startswith(("Unknown indicator", "Indicator ", "Data preparation failed")) else 422
        return JSONResponse(status_code=status_code, content={"detail": str(exc)})

    all_results = [*overlays, *panes]
    warnings = [warning for result in all_results for warning in result.warnings]
    response = ChartDataResponse(
        asset=body.asset,
        start_date=body.start_date,
        end_date=body.end_date,
        frequency=body.frequency,
        adjust=body.adjust,
        candles=_candles(data),
        overlays=overlays,
        panes=panes,
        meta={
            "data_count": len(data),
            "indicator_count": len(all_results),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "source": "local",
        },
        warnings=warnings,
    )
    return response


def create_data_provider(settings: Settings) -> TushareProvider:
    return TushareProvider(settings.tushare.token)


def _validate_indicator_requests(requests: list, location: str) -> None:
    for item in requests:
        definition = get_indicator_definition(item.id)
        _validate_location(definition, location)


def _calculate_results(
    data: pd.DataFrame,
    requests: list,
    location: str,
) -> list[IndicatorResult]:
    results: list[IndicatorResult] = []
    for item in requests:
        definition = get_indicator_definition(item.id)
        _validate_location(definition, location)
        results.append(calculate_indicator(definition, data, item.params))
    return results


def _validate_location(definition: IndicatorDefinition, location: str) -> None:
    if location not in definition.allowed_locations:
        msg = f"Indicator {definition.id} cannot be used as {location}"
        raise ValueError(msg)


def _candles(data: pd.DataFrame) -> list[dict[str, str | float | None]]:
    return [
        {
            "trade_date": str(row["trade_date"]),
            "open": _json_number(row.get("open")),
            "high": _json_number(row.get("high")),
            "low": _json_number(row.get("low")),
            "close": _json_number(row.get("close")),
            "volume": _json_number(row.get("volume", row.get("vol"))),
            "amount": _json_number(row.get("amount")),
        }
        for row in data.to_dict("records")
    ]


def _raise_for_unprepared_assets(preparation: dict[str, PreparedAsset]) -> None:
    failed = [item for item in preparation.values() if item.status != "ready"]
    if not failed:
        return

    details = "; ".join(f"{item.asset.key}: {item.message}" for item in failed)
    msg = f"Data preparation failed for {details}"
    raise ValueError(msg)


def _json_number(value: object) -> float | None:
    if value is None or pd.isna(value):
        return None
    return round(float(value), 6)
