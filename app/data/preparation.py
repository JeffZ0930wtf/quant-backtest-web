from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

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
    sync_trade_calendar,
)
from app.market.scope import AssetRef, AssetType, MarketScope


PreparationStatus = Literal["ready", "missing", "sync_failed"]


class PreparedAsset(BaseModel):
    asset: AssetRef
    before: AssetAvailability
    after: AssetAvailability
    synced: bool
    sync_rows: int = 0
    status: PreparationStatus
    message: str


@dataclass(frozen=True)
class DataPreparationService:
    provider: MarketDataProvider
    store: MarketDataStore

    def prepare(self, scope: MarketScope) -> dict[str, PreparedAsset]:
        self._ensure_trade_calendar(scope)
        availability_service = DataAvailabilityService(DuckDBMarketData(self.store))
        results: dict[str, PreparedAsset] = {}

        for asset in scope.assets:
            before = availability_service.check_asset(asset, scope)
            if before.covers_requested_range:
                results[asset.key] = PreparedAsset(
                    asset=asset,
                    before=before,
                    after=before,
                    synced=False,
                    status="ready",
                    message="local data covers requested range",
                )
                continue

            results[asset.key] = self._sync_and_check(asset, scope, before, availability_service)

        return results

    def _ensure_trade_calendar(self, scope: MarketScope) -> None:
        if not scope.start_date and not scope.end_date:
            return

        market_data = DuckDBMarketData(self.store)
        calendar = market_data.trade_calendar(
            exchange="SSE",
            start_date=scope.start_date,
            end_date=scope.end_date,
            fields=["cal_date", "is_open"],
        )
        if not calendar.empty:
            return

        try:
            sync_trade_calendar(
                self.provider,
                self.store,
                exchange="SSE",
                start_date=scope.start_date,
                end_date=scope.end_date,
            )
        except Exception:
            return

    def _sync_and_check(
        self,
        asset: AssetRef,
        scope: MarketScope,
        before: AssetAvailability,
        availability_service: DataAvailabilityService,
    ) -> PreparedAsset:
        try:
            sync_result = self._sync_asset(asset, scope)
        except Exception as exc:
            after = _safe_check_asset(availability_service, asset, scope)
            return PreparedAsset(
                asset=asset,
                before=before,
                after=after,
                synced=False,
                sync_rows=0,
                status="sync_failed",
                message=str(exc),
            )

        after = _safe_check_asset(availability_service, asset, scope)
        if after.covers_requested_range:
            return PreparedAsset(
                asset=asset,
                before=before,
                after=after,
                synced=True,
                sync_rows=sync_result.rows if sync_result else 0,
                status="ready",
                message="market data synced",
            )

        return PreparedAsset(
            asset=asset,
            before=before,
            after=after,
            synced=True,
            sync_rows=sync_result.rows if sync_result else 0,
            status="missing",
            message="market data is still missing after sync",
        )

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


def _safe_check_asset(
    availability_service: DataAvailabilityService,
    asset: AssetRef,
    scope: MarketScope,
) -> AssetAvailability:
    try:
        return availability_service.check_asset(asset, scope)
    except ValueError:
        return AssetAvailability(
            asset=asset,
            exists=False,
            requested_start_date=scope.start_date,
            requested_end_date=scope.end_date,
        )
