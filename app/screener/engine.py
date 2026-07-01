from __future__ import annotations

from typing import Any, cast

import pandas as pd

from app.assets.normalization import normalize_stock_code
from app.indicators.calculators import calculate_indicator
from app.indicators.registry import get_indicator_definition
from app.market.scope import AssetRef
from app.screener.models import FieldValue, ScreenerCandidate, ScreenerRequest, ScreenerResponse
from app.screener.rules import apply_sort, evaluate_filters


class ScreenerEngine:
    def run(self, request: ScreenerRequest, market_data: dict[str, pd.DataFrame]) -> ScreenerResponse:
        if request.universe.type != "manual":
            msg = "Universe type all_a is not supported in phase B"
            raise ValueError(msg)

        assets = [normalize_stock_code(code) for code in request.universe.codes]
        warnings: list[str] = []
        rows: list[dict[str, FieldValue | AssetRef]] = []

        for asset in assets:
            data = market_data.get(asset.key)
            if data is None or data.empty:
                warnings.append(f"No market data for asset: {asset.key}")
                continue

            history = self._history_until(data, request.trade_date)
            if history.empty or not (history["trade_date"].astype(str) == request.trade_date).any():
                warnings.append(f"No market data on {request.trade_date} for asset: {asset.key}")
                continue

            fields = self._base_fields(history, request.trade_date)
            fields.update(self._indicator_fields(history, request, warnings))
            if evaluate_filters(fields, request.filters):
                rows.append({"asset": asset, **fields})

        sorted_rows = apply_sort(cast(list[dict[str, FieldValue]], rows), request.sort)
        candidates = self._build_candidates(cast(list[dict[str, FieldValue | AssetRef]], sorted_rows), request.limit)

        return ScreenerResponse(
            trade_date=request.trade_date,
            universe_count=len(assets),
            candidate_count=len(candidates),
            results=candidates,
            warnings=warnings,
        )

    @staticmethod
    def _history_until(data: pd.DataFrame, trade_date: str) -> pd.DataFrame:
        frame = data.copy()
        frame["trade_date"] = frame["trade_date"].astype(str)
        frame = frame[frame["trade_date"] <= trade_date].sort_values("trade_date")
        return frame.reset_index(drop=True)

    @staticmethod
    def _base_fields(history: pd.DataFrame, trade_date: str) -> dict[str, FieldValue]:
        current = history[history["trade_date"].astype(str) == trade_date].iloc[-1]
        fields: dict[str, FieldValue] = {}
        for key, value in current.items():
            if key == "vol":
                fields["volume"] = _json_value(value)
            fields[str(key)] = _json_value(value)
        return fields

    @staticmethod
    def _indicator_fields(
        history: pd.DataFrame,
        request: ScreenerRequest,
        warnings: list[str],
    ) -> dict[str, FieldValue]:
        fields: dict[str, FieldValue] = {}
        for indicator in request.indicators:
            definition = get_indicator_definition(indicator.id)
            result = calculate_indicator(definition, history, indicator.params)
            warnings.extend(result.warnings)
            for series in result.series:
                for point in reversed(series.points):
                    if point["trade_date"] == request.trade_date:
                        fields[series.id] = point["value"]
                        break
        return fields

    @staticmethod
    def _without_asset(row: dict[str, FieldValue | AssetRef]) -> dict[str, FieldValue]:
        return {key: value for key, value in row.items() if key != "asset"}

    @staticmethod
    def _build_candidates(
        rows: list[dict[str, FieldValue | AssetRef]],
        limit: int,
    ) -> list[ScreenerCandidate]:
        candidates: list[ScreenerCandidate] = []
        for index, row in enumerate(rows[:limit], start=1):
            asset = row["asset"]
            if not isinstance(asset, AssetRef):
                msg = "Screener row asset is invalid"
                raise ValueError(msg)
            candidates.append(
                ScreenerCandidate(
                    asset=asset,
                    rank=index,
                    fields=ScreenerEngine._without_asset(row),
                )
            )
        return candidates


def _json_value(value: Any) -> FieldValue:
    if pd.isna(value):
        return None
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, (float, int, str, bool)) or value is None:
        return value
    return str(value)
