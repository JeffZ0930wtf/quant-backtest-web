from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.market.scope import AssetRef, AssetType
from app.universe.models import UniverseDefinition, UniverseResult
from app.universe.pit import PitUniverse


@dataclass(frozen=True)
class UniverseService:
    market_data: DuckDBMarketData

    def resolve(self, universe: UniverseDefinition, *, trade_date: str) -> UniverseResult:
        if universe.type == "manual":
            return self._resolve_manual(universe, trade_date)
        return self._resolve_all_a(universe, trade_date)

    @staticmethod
    def _resolve_manual(universe: UniverseDefinition, trade_date: str) -> UniverseResult:
        assets = [AssetRef(asset_type=AssetType.STOCK, code=code) for code in universe.codes]
        return UniverseResult(
            trade_date=trade_date,
            assets=assets,
            raw_count=len(assets),
            filtered_count=len(assets),
        )

    def _resolve_all_a(self, universe: UniverseDefinition, trade_date: str) -> UniverseResult:
        if not self.market_data.store.has_stock_basic():
            msg = "stock_basic is missing; sync stock basic first"
            raise ValueError(msg)

        data = self.market_data.stock_basic()
        raw_count = len(data)
        warnings: list[str] = []
        store = self.market_data.store
        if store.stock_basic_read_path != store.stock_basic_path:
            snapshot = PitUniverse.from_dir(store.base_dir).codes_as_of(
                trade_date, exclude_st=universe.exclude_st, exclude_suspended=False
            )
            data = data[data.ts_code.isin(snapshot.codes)]
            warnings.extend(snapshot.warnings)
        filtered = self._apply_stock_basic_filters(data, universe)

        if universe.local_data_only:
            before = len(filtered)
            filtered = self._filter_existing_daily_bars(filtered)
            skipped = before - len(filtered)
            if skipped:
                warnings.append(f"Skipped {skipped} assets without local daily bars.")

        if len(filtered) > universe.max_universe_size:
            msg = f"Universe size {len(filtered)} exceeds max_universe_size {universe.max_universe_size}"
            raise ValueError(msg)

        assets = [AssetRef(asset_type=AssetType.STOCK, code=str(code)) for code in filtered["ts_code"].tolist()]
        return UniverseResult(
            trade_date=trade_date,
            assets=assets,
            raw_count=raw_count,
            filtered_count=len(assets),
            warnings=warnings,
        )

    @staticmethod
    def _apply_stock_basic_filters(data: pd.DataFrame, universe: UniverseDefinition) -> pd.DataFrame:
        filtered = data.copy()
        if universe.exchanges and "exchange" in filtered.columns:
            filtered = filtered[filtered["exchange"].isin(universe.exchanges)]
        if universe.markets and "market" in filtered.columns:
            filtered = filtered[filtered["market"].isin(universe.markets)]
        if universe.industries and "industry" in filtered.columns:
            filtered = filtered[filtered["industry"].isin(universe.industries)]
        return filtered.reset_index(drop=True)

    def _filter_existing_daily_bars(self, data: pd.DataFrame) -> pd.DataFrame:
        if "ts_code" not in data.columns:
            return data.iloc[0:0].copy()
        mask = [
            self.market_data.store.has_daily_bars(asset_type=AssetType.STOCK, code=str(code))
            for code in data["ts_code"].tolist()
        ]
        return data[mask].reset_index(drop=True)
