from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.core.config import Settings
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.indicators.calculators import calculate_indicator
from app.indicators.models import ChartDataRequest, ChartDataResponse, IndicatorDefinition, IndicatorResult
from app.indicators.registry import get_indicator_definition, list_indicator_definitions
from app.market.history import MarketHistoryService
from app.market.scope import MarketScope


router = APIRouter(prefix="/chart", tags=["chart"])
MAX_CHART_BARS = 10000


@router.get("/indicators")
def chart_indicators() -> list[dict[str, object]]:
    return [definition.model_dump(mode="json") for definition in list_indicator_definitions()]


@router.post("/data", response_model=ChartDataResponse)
def chart_data(request: Request, body: ChartDataRequest) -> object:
    settings: Settings = request.app.state.settings
    store = MarketDataStore(settings.paths.data_dir)
    history_service = MarketHistoryService(DuckDBMarketData(store))

    try:
        _validate_indicator_requests(body.overlays, "overlay")
        _validate_indicator_requests(body.panes, "pane")
        actual_start_date, actual_end_date = _resolve_date_range(history_service, body)
        scope = MarketScope(
            assets=[body.asset],
            start_date=actual_start_date,
            end_date=actual_end_date,
            frequency=body.frequency,
            adjust=body.adjust,
        )
        data = history_service.query(scope)[body.asset.key]
        _raise_for_missing_local_data(data, body.asset.code)
        if len(data) > MAX_CHART_BARS:
            return JSONResponse(
                status_code=413,
                content={"detail": f"Chart data exceeds {MAX_CHART_BARS} bars. Please narrow the date range."},
            )
        overlays = _calculate_results(data, body.overlays, "overlay")
        panes = _calculate_results(data, body.panes, "pane")
    except LookupError as exc:
        return JSONResponse(status_code=404, content={"detail": str(exc)})
    except ValueError as exc:
        status_code = 400 if str(exc).startswith(("Unknown indicator", "Indicator ")) else 422
        return JSONResponse(status_code=status_code, content={"detail": str(exc)})

    all_results = [*overlays, *panes]
    warnings = [warning for result in all_results for warning in result.warnings]
    response = ChartDataResponse(
        asset=body.asset,
        start_date=actual_start_date,
        end_date=actual_end_date,
        frequency=body.frequency,
        adjust=body.adjust,
        candles=_candles(data),
        overlays=overlays,
        panes=panes,
        meta={
            "data_count": len(data),
            "indicator_count": len(all_results),
            "first_trade_date": actual_start_date,
            "latest_trade_date": actual_end_date,
            "visible_bars_hint": min(max(len(data), 60), 140),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "source": "local",
        },
        warnings=warnings,
    )
    return response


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


def _resolve_date_range(history_service: MarketHistoryService, body: ChartDataRequest) -> tuple[str, str]:
    if body.start_date and body.end_date:
        return body.start_date, body.end_date

    scope = MarketScope(
        assets=[body.asset],
        start_date=None,
        end_date=None,
        frequency=body.frequency,
        adjust=body.adjust,
    )
    data = history_service.query(scope)[body.asset.key]
    first_trade_date, latest_trade_date = _infer_local_date_range(data, body.asset.code)
    return body.start_date or first_trade_date, body.end_date or latest_trade_date


def _infer_local_date_range(data: pd.DataFrame, code: str) -> tuple[str, str]:
    _raise_for_missing_local_data(data, code)
    if "trade_date" not in data.columns:
        msg = f"No local market data found for {code}. Please sync data first."
        raise LookupError(msg)
    dates = data["trade_date"].astype(str).sort_values()
    return dates.iloc[0], dates.iloc[-1]


def _raise_for_missing_local_data(data: pd.DataFrame, code: str) -> None:
    if data.empty:
        msg = f"No local market data found for {code}. Please sync data first."
        raise LookupError(msg)


def _json_number(value: object) -> float | None:
    if value is None or pd.isna(value):
        return None
    return round(float(value), 6)
