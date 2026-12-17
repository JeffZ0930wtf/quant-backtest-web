"""Run-scoped Parquet access. Discover dates independently of price and factor columns."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator

import pandas as pd
import pyarrow.parquet as pq

from app.backtest.data import BarRequest, normalize_daily_date
from app.data.storage.duckdb_market_data import _apply_adjustment
from app.market.scope import AdjustMode, MarketScope


@dataclass(frozen=True)
class PinnedFile:
    path: Path
    version: tuple[int, int, int, int]

    @classmethod
    def pin(cls, path: Path) -> PinnedFile:
        stat = path.stat()
        return cls(path, (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))

    def check(self) -> None:
        if self.version != self.pin(self.path).version:
            raise RuntimeError(f"input changed during backtest: {self.path}")

    def identity(self, asset: str, name: str) -> dict:
        # A version stamp, not a hash of an unopened file's contents.
        _, size, modified, _ = self.version
        return {"source": "warehouse", "kind": name, "asset": asset, "path": str(self.path.resolve()),
                "size": size, "mtime_ns": modified, "file_version": list(self.version)}


def read_dates(pinned: PinnedFile) -> list:
    with pq.ParquetFile(pinned.path) as file:
        column = file.read(columns=["trade_date"], use_threads=False)["trade_date"]
        dates = column.to_pandas(use_threads=False).tolist()
    pinned.check()
    return dates


def read_batch(keys: list[str], read: Callable) -> Iterator:
    """Bound concurrent file reads and preserve request order, including exceptions."""
    if len(keys) < 2:
        yield from map(read, keys)
        return
    with ThreadPoolExecutor(max_workers=min(8, len(keys))) as pool:
        for offset in range(0, len(keys), 128):
            yield from pool.map(read, keys[offset:offset + 128])


def projected_fields(request: BarRequest) -> list[str]:
    # Missing volume is governed by the execution policy. Some feeds call it vol.
    return list(dict.fromkeys(("trade_date", "open", "high", "low", "close",
                               "volume", "vol", *request.fields)))


class WarehouseBars:
    """Calendar and prices are pinned to the same per-asset file generation."""

    def __init__(self, files: dict[str, PinnedFile], scope: MarketScope, request: BarRequest):
        self.files = files
        self.scope = scope
        self.request = request
        self.columns = projected_fields(request)
        self.windows: dict[str, tuple[int, int]] = {}
        self.canonical: set[str] = set()

    def _dates(self, key: str) -> list:
        return read_dates(self.files[key])

    def calendars(self, report: Callable[[str], None], *, directory: Path | None = None) -> dict[str, pd.DataFrame]:
        from app.market.input_providers.calendar_index import CalendarIndex

        index = CalendarIndex.open(directory) if directory else None
        segments = {key: index.lookup(key, pinned) if index else None for key, pinned in self.files.items()}
        missing = [key for key, segment in segments.items() if segment is None]
        raw = read_batch(missing, self._dates)
        calendars = {}
        keys = list(self.files)
        tokens = {}
        for i, key in enumerate(keys, 1):
            if segments[key] is not None:
                dates = index.tokens.take(segments[key]).tolist()
                self.canonical.add(key)
            else:
                values = next(raw)
                for value in set(values).difference(tokens):
                    tokens[value] = normalize_daily_date(value)
                dates = sorted(map(tokens.__getitem__, values))
                if dates == values:
                    self.canonical.add(key)
            end = bisect_right(dates, self.scope.end_date) if self.scope.end_date else len(dates)
            if segments[key] is None and len(set(dates[:end])) != end:
                raise ValueError(f"daily input for {key} has duplicate bar dates")
            start = 0
            if self.scope.start_date:
                start = max(0, bisect_left(dates, self.scope.start_date, 0, end) - self.request.lookback)
            self.windows[key] = (start, end)
            calendars[key] = pd.DataFrame({"trade_date": dates[start:end]})
            if i % 64 == 0 or i == len(keys):
                report(f"读取交易日期 {i}/{len(keys)} 资产")
        return calendars

    def _read(self, key: str) -> pd.DataFrame:
        from app.market.strategy_inputs import _normalize_bars, _with_volume_column

        pinned = self.files[key]
        pinned.check()
        columns = list(self.columns)
        if self.scope.adjust != AdjustMode.NONE and "adj_factor" not in columns:
            columns.append("adj_factor")
        with pq.ParquetFile(pinned.path) as file:
            raw = file.read(columns=columns, use_threads=False).to_pandas(use_threads=False)
        pinned.check()
        start, end = self.windows[key]
        raw = _with_volume_column(raw)
        # A normal warehouse file already has sorted, validated, numeric day bars.
        # The calendar scan did the expensive per-day validation for this version.
        required = ("open", "high", "low", "close")
        if (key in self.canonical and "volume" in raw and all(name in raw for name in required)
                and all(pd.api.types.is_numeric_dtype(raw[c]) for c in raw if c != "trade_date")):
            frame = raw.drop(columns=["vol"]) if "vol" in raw else raw
        else:
            frame = _normalize_bars(raw, key)
        # Match the original adjustment anchor, including forward-filled factors
        # before the warm-up window and excluding prices beyond the requested end.
        frame = frame.iloc[:end]
        if self.scope.adjust != AdjustMode.NONE:
            frame = _apply_adjustment(frame, self.scope.adjust, requested_fields=self.columns)
        if "raw_close" in self.columns and "raw_close" not in frame:
            frame = frame.assign(raw_close=frame["close"])
        missing = set(self.request.fields) - set(frame.columns)
        if missing:
            raise ValueError(f"missing requested bar fields for {key}: {sorted(missing)}")
        return frame.iloc[start:].reset_index(drop=True)

    def load(self, keys: list[str]) -> Iterator[tuple[str, pd.DataFrame]]:
        yield from zip(keys, read_batch(keys, self._read))
