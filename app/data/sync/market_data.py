from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import pandas as pd

from app.data.storage.parquet_store import MarketDataStore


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


@dataclass(frozen=True)
class SyncResult:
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
