from __future__ import annotations

from dataclasses import dataclass, field

from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.market.scope import AssetRef

DailyBasicValue = bool | int | float | str | None


@dataclass(frozen=True)
class DailyBasicSnapshot:
    data: dict[str, dict[str, DailyBasicValue]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class DailyBasicService:
    market_data: DuckDBMarketData

    def load_for_assets(
        self,
        *,
        assets: list[AssetRef],
        trade_date: str,
        fields: list[str],
    ) -> DailyBasicSnapshot:
        data: dict[str, dict[str, DailyBasicValue]] = {}
        warnings: list[str] = []

        for asset in assets:
            frame = self.market_data.daily_basic(
                code=asset.code,
                start_date=trade_date,
                end_date=trade_date,
                fields=["trade_date", *fields],
            )
            if frame.empty:
                warnings.append(f"No daily basic data on {trade_date} for asset: {asset.key}")
                continue

            row = frame.iloc[-1]
            data[asset.key] = {
                field: _json_value(row[field])
                for field in fields
                if field in row
            }

        return DailyBasicSnapshot(data=data, warnings=warnings)


def _json_value(value: object) -> DailyBasicValue:
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float, str)) or value is None:
        return value
    return str(value)
