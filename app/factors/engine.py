from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pandas as pd

from app.factors.models import FactorRequest, FactorResult, FactorRow, FieldValue
from app.factors.registry import resolve_factor_request
from app.indicators.calculators import calculate_indicator
from app.indicators.registry import get_indicator_definition
from app.market.scope import AssetRef


class FactorEngine:
    def calculate(
        self,
        *,
        trade_date: str,
        assets: list[AssetRef],
        factor_requests: list[FactorRequest],
        market_data: dict[str, pd.DataFrame],
        daily_basic_data: dict[str, Mapping[str, FieldValue]] | None = None,
    ) -> FactorResult:
        rows: list[FactorRow] = []
        warnings: list[str] = []

        for asset in assets:
            data = market_data.get(asset.key)
            if data is None or data.empty:
                warnings.append(f"No market data for asset: {asset.key}")
                continue

            history = self._history_until(data, trade_date)
            if history.empty or not (history["trade_date"].astype(str) == trade_date).any():
                warnings.append(f"No market data on {trade_date} for asset: {asset.key}")
                continue

            fields = self._base_fields(history, trade_date)
            for request in factor_requests:
                fields.update(
                    self._factor_fields(
                        asset,
                        history,
                        trade_date,
                        request,
                        daily_basic_data or {},
                        warnings,
                    )
                )
            rows.append(FactorRow(asset=asset, fields=fields))

        return FactorResult(trade_date=trade_date, rows=rows, warnings=warnings)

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
        for key in ("open", "high", "low", "close", "amount", "pct_chg"):
            if key in current:
                fields[key] = _json_value(current[key], key=key)
        if "vol" in current:
            fields["volume"] = _json_value(current["vol"], key="volume")
        elif "volume" in current:
            fields["volume"] = _json_value(current["volume"], key="volume")
        fields["trade_date"] = trade_date
        return fields

    def _factor_fields(
        self,
        asset: AssetRef,
        history: pd.DataFrame,
        trade_date: str,
        request: FactorRequest,
        daily_basic_data: dict[str, Mapping[str, FieldValue]],
        warnings: list[str],
    ) -> dict[str, FieldValue]:
        resolved = resolve_factor_request(request)
        if resolved.definition.kind == "static":
            return self._daily_basic_fields(
                asset,
                trade_date,
                daily_basic_data,
                resolved.output_fields,
                resolved.definition.output_fields,
                warnings,
            )
        if resolved.definition.kind == "market":
            return {field: self._base_fields(history, trade_date).get(field) for field in resolved.output_fields}
        if resolved.definition.kind == "window":
            return self._window_fields(history, resolved.definition.id, resolved.params, resolved.output_fields)
        if resolved.definition.kind == "indicator":
            return self._indicator_fields(history, trade_date, request, resolved.output_fields, warnings)
        return {}

    @staticmethod
    def _daily_basic_fields(
        asset: AssetRef,
        trade_date: str,
        daily_basic_data: dict[str, Mapping[str, FieldValue]],
        output_fields: list[str],
        source_fields: list[str],
        warnings: list[str],
    ) -> dict[str, FieldValue]:
        snapshot = daily_basic_data.get(asset.key)
        if snapshot is None:
            warnings.append(f"No daily basic data on {trade_date} for asset: {asset.key}")
            return {output_field: None for output_field in output_fields}
        return {
            output_field: _json_value(snapshot.get(source_field))
            for output_field, source_field in zip(output_fields, source_fields, strict=False)
        }

    @staticmethod
    def _window_fields(
        history: pd.DataFrame,
        factor_id: str,
        params: dict[str, Any],
        output_fields: list[str],
    ) -> dict[str, FieldValue]:
        window = int(params["window"])
        output_field = output_fields[0]
        if factor_id == "return_pct":
            if len(history) < window + 1:
                return {output_field: None}
            current = _json_value(history.iloc[-1]["close"])
            previous = _json_value(history.iloc[-(window + 1)]["close"])
            if not isinstance(current, (int, float)) or not isinstance(previous, (int, float)) or previous == 0:
                return {output_field: None}
            return {output_field: round((current / previous) - 1, 10)}

        source_field = "amount" if factor_id == "avg_amount" else "vol"
        if len(history) < window or source_field not in history.columns:
            return {output_field: None}
        values = [
            _json_value(value, key="amount" if factor_id == "avg_amount" else "volume")
            for value in history.tail(window)[source_field].tolist()
        ]
        numeric_values = [value for value in values if isinstance(value, (int, float))]
        if len(numeric_values) != window:
            return {output_field: None}
        return {output_field: sum(numeric_values) / window}

    @staticmethod
    def _indicator_fields(
        history: pd.DataFrame,
        trade_date: str,
        request: FactorRequest,
        output_fields: list[str],
        warnings: list[str],
    ) -> dict[str, FieldValue]:
        definition = get_indicator_definition(request.id)
        result = calculate_indicator(definition, history, request.params)
        warnings.extend(result.warnings)

        fields: dict[str, FieldValue] = {}
        for series, output_field in zip(result.series, output_fields, strict=False):
            for point in reversed(series.points):
                if point["trade_date"] == trade_date:
                    fields[output_field] = _json_value(point["value"])
                    break
        return fields


def _json_value(value: Any, *, key: str | None = None) -> FieldValue:
    if pd.isna(value):
        return None
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        normalized = float(value)
        if key == "volume":
            normalized *= 100
        elif key == "amount":
            normalized *= 1000
        elif key == "pct_chg":
            normalized /= 100
        return normalized
    if isinstance(value, str) or value is None:
        return value
    return str(value)
