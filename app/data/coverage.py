from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from pydantic import BaseModel

from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore


class StockCoverage(BaseModel):
    stock_basic_exists: bool
    trade_calendar_exists: bool
    stock_basic_count: int
    daily_file_count: int
    daily_basic_file_count: int
    daily_range_ready_count: int | None = None
    daily_basic_range_ready_count: int | None = None
    daily_exact_date_ready_count: int | None = None
    daily_basic_exact_date_ready_count: int | None = None
    daily_ready_ratio: float | None = None
    daily_basic_ready_ratio: float | None = None
    daily_health: str = "missing"
    daily_basic_health: str = "missing"
    start_date: str | None = None
    end_date: str | None = None
    trade_date: str | None = None
    warnings: list[str]


@dataclass(frozen=True)
class DataCoverageService:
    store: MarketDataStore

    def stock_coverage(
        self,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
        trade_date: str | None = None,
    ) -> StockCoverage:
        daily_files = self._dataset_files("daily")
        daily_basic_files = self._dataset_files("daily_basic")
        stock_basic_count = self._stock_basic_count()
        daily_range_ready_count = self._range_ready_count(daily_files, start_date, end_date)
        daily_basic_range_ready_count = self._range_ready_count(daily_basic_files, start_date, end_date)
        daily_exact_date_ready_count = self._exact_date_ready_count(daily_files, trade_date)
        daily_basic_exact_date_ready_count = self._exact_date_ready_count(daily_basic_files, trade_date)
        daily_ready_count = daily_exact_date_ready_count if trade_date else len(daily_files)
        daily_basic_ready_count = daily_basic_exact_date_ready_count if trade_date else len(daily_basic_files)
        daily_ready_ratio, daily_health = self._health(daily_ready_count, stock_basic_count)
        daily_basic_ready_ratio, daily_basic_health = self._health(daily_basic_ready_count, stock_basic_count)
        return StockCoverage(
            stock_basic_exists=self.store.has_stock_basic(),
            trade_calendar_exists=self.store.has_trade_calendar("SSE"),
            stock_basic_count=stock_basic_count,
            daily_file_count=len(daily_files),
            daily_basic_file_count=len(daily_basic_files),
            daily_range_ready_count=daily_range_ready_count,
            daily_basic_range_ready_count=daily_basic_range_ready_count,
            daily_exact_date_ready_count=daily_exact_date_ready_count,
            daily_basic_exact_date_ready_count=daily_basic_exact_date_ready_count,
            daily_ready_ratio=daily_ready_ratio,
            daily_basic_ready_ratio=daily_basic_ready_ratio,
            daily_health=daily_health,
            daily_basic_health=daily_basic_health,
            start_date=start_date,
            end_date=end_date,
            trade_date=trade_date,
            warnings=[],
        )

    def _stock_basic_count(self) -> int:
        """基准股票数：本地 stock_basic 只有少量样板行时，用 universe 全量表兜底。"""
        count = 0
        if self.store.has_stock_basic():
            count = len(DuckDBMarketData(self.store).stock_basic(fields=["ts_code"]))
        universe_file = self.store.base_dir / "universe" / "stock_basic.parquet"
        if count < 100 and universe_file.exists():
            try:
                count = max(count, len(pd.read_parquet(universe_file, columns=["ts_code"])))
            except Exception:  # 读不出来就用原值
                pass
        return count


    def _health(self, ready_count: int | None, total_count: int) -> tuple[float | None, str]:
        if total_count <= 0:
            return None, "missing"
        ready = ready_count or 0
        ratio = ready / total_count
        if ready == 0:
            return ratio, "missing"
        if ratio >= 0.95:
            return ratio, "good"
        if ratio >= 0.80:
            return ratio, "warning"
        return ratio, "bad"

    def _dataset_files(self, dataset: str) -> list[Path]:
        root = self.store.base_dir / "stock" / dataset
        if not root.exists():
            return []
        return sorted(root.glob("code=*/data.parquet"))

    def _range_ready_count(
        self,
        files: list[Path],
        start_date: str | None,
        end_date: str | None,
    ) -> int | None:
        if not start_date and not end_date:
            return None
        return sum(
            1
            for path in files
            if self._file_covers_range(path, start_date=start_date, end_date=end_date)
        )

    def _exact_date_ready_count(self, files: list[Path], trade_date: str | None) -> int | None:
        if not trade_date:
            return None
        return sum(1 for path in files if self._file_has_trade_date(path, trade_date=trade_date))

    def _file_covers_range(
        self,
        path: Path,
        *,
        start_date: str | None,
        end_date: str | None,
    ) -> bool:
        data = self._read_trade_dates(path)
        if data.empty:
            return False
        min_date = str(data["trade_date"].min())
        max_date = str(data["trade_date"].max())
        starts_ok = start_date is None or min_date <= start_date
        ends_ok = end_date is None or max_date >= end_date
        return starts_ok and ends_ok

    def _file_has_trade_date(self, path: Path, *, trade_date: str) -> bool:
        data = self._read_trade_dates(path)
        if data.empty:
            return False
        return trade_date in set(data["trade_date"].astype(str))

    def _read_trade_dates(self, path: Path) -> pd.DataFrame:
        data = pd.read_parquet(path, columns=["trade_date"])
        data["trade_date"] = data["trade_date"].astype(str)
        return data
