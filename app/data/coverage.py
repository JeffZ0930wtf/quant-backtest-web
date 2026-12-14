from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from pydantic import BaseModel

from app.data.inventory import InventorySnapshot, scan_inventory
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
    expected_count: int | None = None
    warnings: list[str]


@dataclass(frozen=True)
class DataCoverageService:
    """统计本地已入库的日线 / 每日指标覆盖情况。

    健康度的分母不是「stock_basic 里的全部代码」，而是**该时点在市的代码数**：

    - 指定 ``trade_date``：只统计当天在市（已上市、未退市）的股票；
    - 指定 ``start_date``/``end_date``：只统计区间内存在过的股票；
    - 都不指定：用 universe 全表（含退市股）。

    否则 344 只退市股会把分母抬高、健康度被误判成 warning。
    单只股票的「覆盖」也按它的上市/退市窗口判断：2015 年上市的新股只要数据从
    上市日开始，就算覆盖了 2014 年以来的区间。
    """

    store: MarketDataStore

    def stock_coverage(
        self,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
        trade_date: str | None = None,
        inventory: InventorySnapshot | None = None,
    ) -> StockCoverage:
        inventory = inventory or scan_inventory(self.store.base_dir)
        daily_files = self._dataset_files("daily", inventory=inventory)
        daily_basic_files = self._dataset_files("daily_basic", inventory=inventory)
        stock_basic_count = self._stock_basic_count()
        universe = self._load_universe()

        expected_count = self._expected_count(
            universe,
            stock_basic_count,
            start_date=start_date,
            end_date=end_date,
            trade_date=trade_date,
        )

        daily_range_ready_count = self._range_ready_count(
            daily_files,
            start_date,
            end_date,
            universe=universe,
            trade_date=trade_date,
            inventory=inventory,
        )
        daily_basic_range_ready_count = self._range_ready_count(
            daily_basic_files,
            start_date,
            end_date,
            universe=universe,
            trade_date=trade_date,
            inventory=inventory,
        )
        daily_exact_date_ready_count = self._exact_date_ready_count(
            daily_files, trade_date=trade_date, universe=universe
        )
        daily_basic_exact_date_ready_count = self._exact_date_ready_count(
            daily_basic_files, trade_date=trade_date, universe=universe
        )

        daily_ready_count = self._ready_count(
            trade_date=trade_date,
            start_date=start_date,
            end_date=end_date,
            exact_count=daily_exact_date_ready_count,
            range_count=daily_range_ready_count,
            file_count=len(daily_files),
        )
        daily_basic_ready_count = self._ready_count(
            trade_date=trade_date,
            start_date=start_date,
            end_date=end_date,
            exact_count=daily_basic_exact_date_ready_count,
            range_count=daily_basic_range_ready_count,
            file_count=len(daily_basic_files),
        )

        daily_ready_ratio, daily_health = self._health(daily_ready_count, expected_count)
        daily_basic_ready_ratio, daily_basic_health = self._health(daily_basic_ready_count, expected_count)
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
            expected_count=expected_count,
            warnings=[],
        )

    # ---------------------------------------------------------------- 分母

    def _load_universe(self) -> dict[str, tuple[str | None, str | None]] | None:
        """读 universe 全量表，返回 {code: (list_date, delist_date)}。"""
        path = self.store.base_dir / "universe" / "stock_basic.parquet"
        if not path.exists():
            return None
        try:
            frame = pd.read_parquet(path, columns=["ts_code", "list_date", "delist_date"])
        except Exception:  # 列不全就当没有
            return None
        universe: dict[str, tuple[str | None, str | None]] = {}
        for row in frame.itertuples(index=False):
            code = str(row.ts_code)
            universe[code] = (_clean_date(getattr(row, "list_date", None)), _clean_date(getattr(row, "delist_date", None)))
        return universe or None

    def _expected_count(
        self,
        universe: dict[str, tuple[str | None, str | None]] | None,
        fallback: int,
        *,
        start_date: str | None,
        end_date: str | None,
        trade_date: str | None,
    ) -> int:
        if not universe:
            return fallback
        if trade_date:
            return sum(1 for window in universe.values() if _alive_on(window, trade_date))
        if start_date or end_date:
            lo = start_date or "00000000"
            hi = end_date or "99999999"
            return sum(1 for window in universe.values() if _alive_in_range(window, lo, hi))
        return len(universe)

    def _ready_count(
        self,
        *,
        trade_date: str | None,
        start_date: str | None,
        end_date: str | None,
        exact_count: int | None,
        range_count: int | None,
        file_count: int,
    ) -> int:
        if trade_date:
            return exact_count or 0
        if start_date or end_date:
            return range_count or 0
        return file_count

    # ---------------------------------------------------------------- 分子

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

    def _dataset_files(
        self,
        dataset: str,
        *,
        inventory: InventorySnapshot | None = None,
    ) -> list[Path]:
        snapshot = inventory or scan_inventory(self.store.base_dir)
        return sorted(
            self.store.base_dir.expanduser().resolve() / entry.relative_path
            for entry in snapshot.entries
            if entry.asset_type == "stock" and entry.kind == dataset and entry.code is not None
        )

    def _range_ready_count(
        self,
        files: list[Path],
        start_date: str | None,
        end_date: str | None,
        *,
        universe: dict[str, tuple[str | None, str | None]] | None = None,
        trade_date: str | None = None,
        inventory: InventorySnapshot | None = None,
    ) -> int | None:
        if not start_date and not end_date:
            return None
        count = 0
        for path in files:
            code = _code_from_path(path)
            window = universe.get(code) if universe else None
            if window and not _alive_in_range(window, start_date or "00000000", end_date or "99999999"):
                continue
            if self._file_covers_range(
                path,
                start_date=start_date,
                end_date=end_date,
                window=window,
                inventory=inventory,
            ):
                count += 1
        return count

    def _exact_date_ready_count(
        self,
        files: list[Path],
        trade_date: str | None,
        *,
        universe: dict[str, tuple[str | None, str | None]] | None = None,
    ) -> int | None:
        if not trade_date:
            return None
        count = 0
        for path in files:
            code = _code_from_path(path)
            window = universe.get(code) if universe else None
            if window and not _alive_on(window, trade_date):
                continue
            if self._file_has_trade_date(path, trade_date=trade_date):
                count += 1
        return count

    def _file_covers_range(
        self,
        path: Path,
        *,
        start_date: str | None,
        end_date: str | None,
        window: tuple[str | None, str | None] | None = None,
        inventory: InventorySnapshot | None = None,
    ) -> bool:
        snapshot = inventory or scan_inventory(self.store.base_dir)
        entry = snapshot.entry_for_path(path)
        if entry is None or not entry.rows or entry.start_date is None or entry.end_date is None:
            return False
        min_date = entry.start_date
        max_date = entry.end_date
        expected_start = start_date
        expected_end = end_date
        if window:
            list_date, delist_date = window
            if list_date:
                expected_start = max(expected_start, list_date) if expected_start else list_date
            if delist_date:
                expected_end = min(expected_end, delist_date) if expected_end else delist_date
        if expected_start and expected_end and expected_start > expected_end:
            return True  # 该股在这个区间内本来就不存在
        starts_ok = expected_start is None or min_date <= expected_start
        ends_ok = expected_end is None or max_date >= expected_end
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


def _clean_date(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and pd.isna(value):
        return None
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "nat"}:
        return None
    return text


def _code_from_path(path: Path) -> str:
    name = path.parent.name
    return name[5:] if name.startswith("code=") else name


def _alive_on(window: tuple[str | None, str | None], trade_date: str) -> bool:
    list_date, delist_date = window
    if list_date and trade_date < list_date:
        return False
    if delist_date and trade_date > delist_date:
        return False
    return True


def _alive_in_range(window: tuple[str | None, str | None], start_date: str, end_date: str) -> bool:
    list_date, delist_date = window
    if list_date and list_date > end_date:
        return False
    if delist_date and delist_date < start_date:
        return False
    return True
