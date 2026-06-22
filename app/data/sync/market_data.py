from __future__ import annotations

from pathlib import Path
from typing import Protocol

import pandas as pd
from pydantic import BaseModel

from app.data.storage.parquet_store import MarketDataStore
from app.market.scope import AssetType


class MarketDataProvider(Protocol):
    def fetch_trade_calendar(
        self,
        *,
        exchange: str = "SSE",
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        ...

    def fetch_stock_basic(
        self,
        *,
        exchange: str = "",
        list_status: str = "L",
        fields: str = ...,
    ) -> pd.DataFrame:
        ...

    def fetch_stock_daily(
        self,
        *,
        ts_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        ...

    def fetch_index_daily(
        self,
        *,
        index_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        ...

    def fetch_sector_daily(
        self,
        *,
        sector_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        ...


class SyncResult(BaseModel):
    dataset: str
    rows: int
    path: Path


def sync_trade_calendar(
    provider: MarketDataProvider,
    store: MarketDataStore,
    *,
    exchange: str = "SSE",
    start_date: str | None = None,
    end_date: str | None = None,
) -> SyncResult:
    data = provider.fetch_trade_calendar(
        exchange=exchange,
        start_date=start_date,
        end_date=end_date,
    )
    path = store.write_trade_calendar(data, exchange=exchange)
    return SyncResult(dataset=f"stock.trade_cal.{exchange}", rows=len(data), path=path)


def sync_stock_basic(provider: MarketDataProvider, store: MarketDataStore) -> SyncResult:
    data = provider.fetch_stock_basic()
    path = store.write_stock_basic(data)
    return SyncResult(dataset="stock.basic", rows=len(data), path=path)


def sync_stock_daily(
    provider: MarketDataProvider,
    store: MarketDataStore,
    *,
    ts_code: str,
    start_date: str | None = None,
    end_date: str | None = None,
) -> SyncResult:
    data = provider.fetch_stock_daily(
        ts_code=ts_code,
        start_date=start_date,
        end_date=end_date,
    )
    return _write_daily_bars(store, data, asset_type=AssetType.STOCK, code=ts_code)


def sync_index_daily(
    provider: MarketDataProvider,
    store: MarketDataStore,
    *,
    index_code: str,
    start_date: str | None = None,
    end_date: str | None = None,
) -> SyncResult:
    data = provider.fetch_index_daily(
        index_code=index_code,
        start_date=start_date,
        end_date=end_date,
    )
    return _write_daily_bars(store, data, asset_type=AssetType.INDEX, code=index_code)


def sync_sector_daily(
    provider: MarketDataProvider,
    store: MarketDataStore,
    *,
    sector_code: str,
    start_date: str | None = None,
    end_date: str | None = None,
) -> SyncResult:
    data = provider.fetch_sector_daily(
        sector_code=sector_code,
        start_date=start_date,
        end_date=end_date,
    )
    return _write_daily_bars(store, data, asset_type=AssetType.SECTOR, code=sector_code)


def _write_daily_bars(
    store: MarketDataStore,
    data: pd.DataFrame,
    *,
    asset_type: AssetType,
    code: str,
) -> SyncResult:
    data = _normalize_daily_bars(data)
    path = store.write_daily_bars(data, asset_type=asset_type, code=code)
    return SyncResult(dataset=f"{asset_type.value}.daily.{code}", rows=len(data), path=path)


def _normalize_daily_bars(data: pd.DataFrame) -> pd.DataFrame:
    normalized = data.copy()
    if "pct_change" in normalized.columns and "pct_chg" not in normalized.columns:
        normalized = normalized.rename(columns={"pct_change": "pct_chg"})
    return normalized
