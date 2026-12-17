from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from app.market.scope import AssetType


@dataclass(frozen=True)
class BatchWriteResult:
    rows: int
    files: int
    paths: list[Path]


@dataclass(frozen=True)
class MarketDataStore:
    base_dir: Path

    def __post_init__(self) -> None:
        object.__setattr__(self, "base_dir", Path(self.base_dir))

    @property
    def stock_basic_path(self) -> Path:
        return self.base_dir / "stock" / "basic" / "data.parquet"

    def trade_calendar_path(self, exchange: str = "SSE") -> Path:
        return self.base_dir / "stock" / "trade_cal" / f"exchange={exchange}" / "data.parquet"

    def daily_bars_path(self, asset_type: AssetType | str, code: str) -> Path:
        asset_type_value = asset_type.value if isinstance(asset_type, AssetType) else asset_type
        return self.base_dir / asset_type_value / "daily" / f"code={code}" / "data.parquet"

    def daily_basic_path(self, code: str) -> Path:
        return self.base_dir / "stock" / "daily_basic" / f"code={code}" / "data.parquet"

    def financials_path(self, code: str) -> Path:
        return self.base_dir / "stock" / "financials" / f"code={code}" / "data.parquet"

    def write_stock_basic(self, data: pd.DataFrame) -> Path:
        return self._write(_sort_stock_basic(data), self.stock_basic_path)

    def write_trade_calendar(self, data: pd.DataFrame, *, exchange: str = "SSE") -> Path:
        return self._write(data, self.trade_calendar_path(exchange))

    def write_daily_bars(
        self,
        data: pd.DataFrame,
        *,
        asset_type: AssetType | str,
        code: str,
        overwrite: bool = False,
    ) -> Path:
        path = self.daily_bars_path(asset_type, code)
        if overwrite or not path.exists():
            return self._write(_sort_trade_date_data(data, "daily bars"), path)

        existing = pd.read_parquet(path)
        merged = pd.concat([existing, data], ignore_index=True)
        return self._write(_sort_trade_date_data(merged, "daily bars"), path)

    def write_daily_basic(
        self,
        data: pd.DataFrame,
        *,
        code: str,
        overwrite: bool = False,
    ) -> Path:
        path = self.daily_basic_path(code)
        if overwrite or not path.exists():
            return self._write(_sort_daily_basic(data), path)

        existing = pd.read_parquet(path)
        merged = pd.concat([existing, data], ignore_index=True)
        return self._write(_sort_daily_basic(merged), path)

    def upsert_daily_basic_batch(
        self,
        data: pd.DataFrame,
        *,
        overwrite: bool = False,
    ) -> BatchWriteResult:
        if "ts_code" not in data.columns:
            msg = "daily basic batch data must include ts_code"
            raise ValueError(msg)

        paths: list[Path] = []
        for code, group in data.groupby("ts_code", sort=True):
            path = self.write_daily_basic(group.reset_index(drop=True), code=str(code), overwrite=overwrite)
            paths.append(path)

        return BatchWriteResult(rows=len(data), files=len(paths), paths=paths)

    def bulk_upsert_daily_bars(
        self,
        data: pd.DataFrame,
        *,
        overwrite: bool = False,
    ) -> BatchWriteResult:
        if "ts_code" not in data.columns:
            msg = "daily bars batch data must include ts_code"
            raise ValueError(msg)

        paths: list[Path] = []
        for code, group in data.groupby("ts_code", sort=True):
            path = self.write_daily_bars(
                group.reset_index(drop=True),
                asset_type=AssetType.STOCK,
                code=str(code),
                overwrite=overwrite,
            )
            paths.append(path)

        return BatchWriteResult(rows=len(data), files=len(paths), paths=paths)

    def bulk_upsert_daily_basic(
        self,
        data: pd.DataFrame,
        *,
        overwrite: bool = False,
    ) -> BatchWriteResult:
        return self.upsert_daily_basic_batch(data, overwrite=overwrite)

    @property
    def stock_basic_read_path(self) -> Path:
        current = self.base_dir / "universe" / "stock_basic.parquet"
        return current if current.is_file() else self.stock_basic_path

    def has_stock_basic(self) -> bool:
        return self.stock_basic_read_path.exists()

    def has_trade_calendar(self, exchange: str = "SSE") -> bool:
        return self.trade_calendar_path(exchange).exists()

    def has_daily_bars(self, asset_type: AssetType | str, code: str) -> bool:
        return self.daily_bars_path(asset_type, code).exists()

    def has_daily_basic(self, code: str) -> bool:
        return self.daily_basic_path(code).exists()

    def _write(self, data: pd.DataFrame, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = -1
        temp_path: Path | None = None
        try:
            descriptor, name = tempfile.mkstemp(
                prefix=f".{path.name}.",
                suffix=".tmp",
                dir=path.parent,
            )
            temp_path = Path(name)
            os.close(descriptor)
            descriptor = -1
            data.to_parquet(temp_path, index=False)
            os.replace(temp_path, path)
        except Exception:
            if descriptor >= 0:
                os.close(descriptor)
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise
        from app.data.inventory import invalidate_inventory

        invalidate_inventory(self.base_dir, [path])
        return path


def _sort_daily_basic(data: pd.DataFrame) -> pd.DataFrame:
    return _sort_trade_date_data(data, "daily basic")


def _sort_stock_basic(data: pd.DataFrame) -> pd.DataFrame:
    if "ts_code" not in data.columns:
        msg = "stock basic data must include ts_code"
        raise ValueError(msg)
    return (
        data.drop_duplicates(subset=["ts_code"], keep="last")
        .sort_values("ts_code")
        .reset_index(drop=True)
    )


def _sort_trade_date_data(data: pd.DataFrame, dataset: str) -> pd.DataFrame:
    if "trade_date" not in data.columns:
        msg = f"{dataset} data must include trade_date"
        raise ValueError(msg)
    return (
        data.drop_duplicates(subset=["trade_date"], keep="last")
        .sort_values("trade_date")
        .reset_index(drop=True)
    )
