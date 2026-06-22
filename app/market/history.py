from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.market.scope import AdjustMode, Frequency, MarketScope


@dataclass(frozen=True)
class MarketHistoryService:
    market_data: DuckDBMarketData

    def query(self, scope: MarketScope) -> dict[str, pd.DataFrame]:
        self._validate_supported_scope(scope)

        return {
            asset.key: self.market_data.history(
                asset_type=asset.asset_type,
                code=asset.code,
                start_date=scope.start_date,
                end_date=scope.end_date,
            )
            for asset in scope.assets
        }

    def _validate_supported_scope(self, scope: MarketScope) -> None:
        if scope.frequency != Frequency.DAILY:
            msg = f"Unsupported frequency for local history query: {scope.frequency.value}"
            raise ValueError(msg)

        if scope.adjust != AdjustMode.NONE:
            msg = f"Unsupported adjust mode for local history query: {scope.adjust.value}"
            raise ValueError(msg)
