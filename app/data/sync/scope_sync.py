from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel

from app.data.availability import AssetAvailability, DataAvailabilityService
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.data.sync.market_data import (
    MarketDataProvider,
    SyncResult,
    sync_index_daily,
    sync_sector_daily,
    sync_stock_daily,
)
from app.market.scope import AssetRef, AssetType, MarketScope


class ScopeAssetSyncResult(BaseModel):
    asset: AssetRef
    before: AssetAvailability
    after: AssetAvailability
    synced: bool
    sync_result: SyncResult | None = None


@dataclass(frozen=True)
class ScopeSyncService:
    provider: MarketDataProvider
    store: MarketDataStore

    def ensure(self, scope: MarketScope) -> dict[str, ScopeAssetSyncResult]:
        availability_service = DataAvailabilityService(DuckDBMarketData(self.store))
        results: dict[str, ScopeAssetSyncResult] = {}

        for asset in scope.assets:
            before = availability_service.check_asset(asset, scope)
            sync_result = None
            synced = False

            if not before.covers_requested_range:
                sync_result = self._sync_asset(asset, scope)
                synced = True

            after = availability_service.check_asset(asset, scope)
            results[asset.key] = ScopeAssetSyncResult(
                asset=asset,
                before=before,
                after=after,
                synced=synced,
                sync_result=sync_result,
            )

        return results

    def _sync_asset(self, asset: AssetRef, scope: MarketScope) -> SyncResult:
        if asset.asset_type == AssetType.STOCK:
            return sync_stock_daily(
                self.provider,
                self.store,
                ts_code=asset.code,
                start_date=scope.start_date,
                end_date=scope.end_date,
            )

        if asset.asset_type == AssetType.INDEX:
            return sync_index_daily(
                self.provider,
                self.store,
                index_code=asset.code,
                start_date=scope.start_date,
                end_date=scope.end_date,
            )

        if asset.asset_type == AssetType.SECTOR:
            return sync_sector_daily(
                self.provider,
                self.store,
                sector_code=asset.code,
                start_date=scope.start_date,
                end_date=scope.end_date,
            )

        msg = f"Unsupported asset type: {asset.asset_type}"
        raise ValueError(msg)
