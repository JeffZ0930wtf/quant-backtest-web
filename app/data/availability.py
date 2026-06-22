from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
from pydantic import BaseModel

from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.market.scope import AssetRef, MarketScope


class AssetAvailability(BaseModel):
    asset: AssetRef
    exists: bool
    rows: int = 0
    start_date: str | None = None
    end_date: str | None = None
    requested_start_date: str | None = None
    requested_end_date: str | None = None
    covers_requested_range: bool = False


@dataclass(frozen=True)
class DataAvailabilityService:
    market_data: DuckDBMarketData
    exchange: str = "SSE"

    def check(self, scope: MarketScope) -> dict[str, AssetAvailability]:
        return {asset.key: self.check_asset(asset, scope) for asset in scope.assets}

    def check_asset(self, asset: AssetRef, scope: MarketScope) -> AssetAvailability:
        data = self.market_data.history(asset_type=asset.asset_type, code=asset.code)
        if data.empty:
            return AssetAvailability(
                asset=asset,
                exists=False,
                requested_start_date=scope.start_date,
                requested_end_date=scope.end_date,
            )

        start_date, end_date = self._date_bounds(data)
        effective_start_date, effective_end_date = self._effective_requested_bounds(scope)
        return AssetAvailability(
            asset=asset,
            exists=True,
            rows=len(data),
            start_date=start_date,
            end_date=end_date,
            requested_start_date=scope.start_date,
            requested_end_date=scope.end_date,
            covers_requested_range=self._covers_requested_range(
                start_date=start_date,
                end_date=end_date,
                requested_start_date=effective_start_date,
                requested_end_date=effective_end_date,
            ),
        )

    def _date_bounds(self, data: pd.DataFrame) -> tuple[str, str]:
        if "trade_date" not in data.columns:
            msg = "Daily history data must include trade_date."
            raise ValueError(msg)

        return str(data["trade_date"].min()), str(data["trade_date"].max())

    def _effective_requested_bounds(self, scope: MarketScope) -> tuple[str | None, str | None]:
        if not scope.start_date and not scope.end_date:
            return None, None

        calendar = self.market_data.trade_calendar(
            exchange=self.exchange,
            start_date=scope.start_date,
            end_date=scope.end_date,
            fields=["cal_date", "is_open"],
        )
        if calendar.empty or "is_open" not in calendar.columns:
            return scope.start_date, scope.end_date

        open_days = calendar[calendar["is_open"] == 1]
        if open_days.empty:
            return None, None

        return str(open_days["cal_date"].min()), str(open_days["cal_date"].max())

    def _covers_requested_range(
        self,
        *,
        start_date: str,
        end_date: str,
        requested_start_date: str | None,
        requested_end_date: str | None,
    ) -> bool:
        starts_ok = requested_start_date is None or start_date <= requested_start_date
        ends_ok = requested_end_date is None or end_date >= requested_end_date
        return starts_ok and ends_ok
