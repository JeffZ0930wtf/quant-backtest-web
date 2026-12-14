"""Shared metadata-only inventory for the existing Parquet data layouts."""

from __future__ import annotations

import hashlib
import json
import os
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cached_property
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from app.assets.catalog import normalize_code


@dataclass(frozen=True)
class InventoryEntry:
    asset_type: str
    code: str | None
    kind: str
    relative_path: str
    size: int
    mtime_ns: int
    rows: int | None
    start_date: str | None
    end_date: str | None
    columns: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset_type": self.asset_type,
            "code": self.code,
            "kind": self.kind,
            "relative_path": self.relative_path,
            "size": self.size,
            "mtime_ns": self.mtime_ns,
            "rows": self.rows,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "columns": list(self.columns),
        }


@dataclass(frozen=True)
class InventorySnapshot:
    entries: tuple[InventoryEntry, ...]
    signature: str
    warnings: tuple[str, ...]
    _data_dir: Path = field(repr=False, compare=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "signature": self.signature,
            "entries": [entry.to_dict() for entry in self.entries],
            "warnings": list(self.warnings),
        }

    @cached_property
    def entries_by_path(self) -> dict[str, InventoryEntry]:
        return {entry.relative_path: entry for entry in self.entries}

    def entry_for_path(self, path: str | Path) -> InventoryEntry | None:
        target = Path(path)
        if not target.is_absolute():
            target = self._data_dir / target
        try:
            relative = target.resolve().relative_to(self._data_dir).as_posix()
        except (OSError, ValueError):
            return None
        return self.entries_by_path.get(relative)


_CACHE: dict[str, InventorySnapshot] = {}
_CACHE_LOCK = threading.RLock()
_RANGE_COLUMNS = {"daily": "trade_date", "daily_basic": "trade_date", "trade_calendar": "cal_date"}


def scan_inventory(data_dir: str | Path, *, refresh: bool = False) -> InventorySnapshot:
    """Scan known Parquet layouts and cache metadata by relative path, size, and mtime."""
    root = Path(data_dir).expanduser().resolve()
    key = str(root)
    paths, listing_warnings = _candidate_paths(root)
    stamps: list[tuple[str, int, int]] = []
    warnings = list(listing_warnings)
    for path in paths:
        relative = path.relative_to(root).as_posix()
        try:
            stat = path.stat()
        except OSError as exc:
            warnings.append(f"{relative}: stat unavailable ({type(exc).__name__})")
            continue
        stamps.append((relative, stat.st_size, stat.st_mtime_ns))
    catalog_stamp = _file_stamp(root / "asset_names.json")
    signature = _signature(stamps, catalog_stamp)

    if not refresh:
        with _CACHE_LOCK:
            cached = _CACHE.get(key)
            if cached is not None and cached.signature == signature:
                return cached

    entries: list[InventoryEntry] = []
    for path in paths:
        try:
            stat = path.stat()
        except OSError as exc:
            relative = path.relative_to(root).as_posix()
            warnings.append(f"{relative}: stat unavailable ({type(exc).__name__})")
            continue
        identity = _classify(root, path)
        if identity is None:
            continue
        asset_type, code, kind = identity
        relative = path.relative_to(root).as_posix()
        entry, warning = _inspect_parquet(
            path,
            relative_path=relative,
            asset_type=asset_type,
            code=code,
            kind=kind,
            size=stat.st_size,
            mtime_ns=stat.st_mtime_ns,
        )
        entries.append(entry)
        if warning:
            warnings.append(warning)

    entries.sort(key=lambda item: (item.relative_path, item.asset_type, item.code or "", item.kind))
    snapshot = InventorySnapshot(
        entries=tuple(entries),
        signature=signature,
        warnings=tuple(sorted(set(warnings))),
        _data_dir=root,
    )
    with _CACHE_LOCK:
        _CACHE[key] = snapshot
    return snapshot


def invalidate_inventory(
    data_dir: str | Path,
    paths: Iterable[str | Path] | None = None,
) -> None:
    """Invalidate one data root after successful writes; path-level pruning is optional."""
    del paths
    root = Path(data_dir).expanduser().resolve()
    with _CACHE_LOCK:
        _CACHE.pop(str(root), None)


def _candidate_paths(root: Path) -> tuple[list[Path], list[str]]:
    paths: list[Path] = []
    warnings: list[str] = []

    for asset_type in ("stock", "etf", "index", "sector"):
        paths.extend(_code_dataset_paths(root / asset_type / "daily", root, warnings))
    paths.extend(_code_dataset_paths(root / "stock" / "daily_basic", root, warnings))

    fixed_paths = (
        root / "stock" / "basic" / "data.parquet",
        root / "universe" / "stock_basic.parquet",
    )
    for path in fixed_paths:
        if path.is_file():
            paths.append(path)

    trade_calendar = root / "stock" / "trade_cal"
    if trade_calendar.is_dir():
        try:
            paths.extend(
                path
                for path in trade_calendar.glob("exchange=*/data.parquet")
                if path.is_file()
            )
        except OSError as exc:
            warnings.append(f"stock/trade_cal: listing unavailable ({type(exc).__name__})")

    return sorted(set(paths), key=lambda path: path.relative_to(root).as_posix()), warnings


def _code_dataset_paths(base: Path, root: Path, warnings: list[str]) -> list[Path]:
    if not base.is_dir():
        return []
    try:
        return [
            path
            for entry in base.iterdir()
            if entry.is_dir() and entry.name.startswith("code=")
            for path in (entry / "data.parquet",)
            if path.is_file()
        ]
    except OSError as exc:
        relative = base.relative_to(root).as_posix()
        warnings.append(f"{relative}: listing unavailable ({type(exc).__name__})")
        return []


def _classify(root: Path, path: Path) -> tuple[str, str | None, str] | None:
    parts = path.relative_to(root).parts
    if parts == ("stock", "basic", "data.parquet"):
        return "stock", None, "basic"
    if parts == ("universe", "stock_basic.parquet"):
        return "stock", None, "universe"
    if (
        len(parts) == 4
        and parts[0] == "stock"
        and parts[1] == "trade_cal"
        and parts[2].startswith("exchange=")
        and parts[3] == "data.parquet"
    ):
        return "stock", parts[2].split("=", 1)[1].upper(), "trade_calendar"
    if (
        len(parts) == 4
        and parts[1] in {"daily", "daily_basic"}
        and parts[2].startswith("code=")
        and parts[3] == "data.parquet"
    ):
        asset_type = parts[0]
        code = normalize_code(parts[2].split("=", 1)[1])
        return asset_type, code, parts[1]
    return None


def _inspect_parquet(
    path: Path,
    *,
    relative_path: str,
    asset_type: str,
    code: str | None,
    kind: str,
    size: int,
    mtime_ns: int,
) -> tuple[InventoryEntry, str | None]:
    try:
        parquet = pq.ParquetFile(path)
        metadata = parquet.metadata
        if metadata is None or metadata.num_rows < 0:
            raise ValueError("invalid parquet metadata")
        columns = tuple(parquet.schema.names)
        rows: int | None = int(metadata.num_rows)
    except Exception as exc:  # corrupt files stay visible in the inventory with a warning
        return (
            InventoryEntry(asset_type, code, kind, relative_path, size, mtime_ns, None, None, None),
            f"{relative_path}: parquet metadata unavailable ({type(exc).__name__})",
        )

    start_date: str | None = None
    end_date: str | None = None
    date_column = _RANGE_COLUMNS.get(kind)
    warning: str | None = None
    if date_column and date_column not in columns:
        warning = f"{relative_path}: required date column {date_column} is missing"
    elif date_column and rows == 0:
        warning = f"{relative_path}: parquet has no rows for a date range"
    elif date_column:
        try:
            start_date, end_date = _date_range_from_metadata(parquet, path, date_column)
            if start_date is None or end_date is None or start_date > end_date:
                start_date = end_date = None
                warning = f"{relative_path}: date range unavailable"
        except Exception as exc:
            warning = f"{relative_path}: date range unavailable ({type(exc).__name__})"
            start_date = end_date = None
    return (
        InventoryEntry(
            asset_type=asset_type,
            code=code,
            kind=kind,
            relative_path=relative_path,
            size=size,
            mtime_ns=mtime_ns,
            rows=rows,
            start_date=start_date,
            end_date=end_date,
            columns=columns,
        ),
        warning,
    )


def _date_range_from_metadata(parquet: Any, path: Path, column_name: str) -> tuple[str | None, str | None]:
    names = list(parquet.schema.names)
    column_index = names.index(column_name)
    starts: list[str] = []
    ends: list[str] = []
    for group_index in range(parquet.metadata.num_row_groups):
        statistics = parquet.metadata.row_group(group_index).column(column_index).statistics
        if statistics is None or statistics.min is None or statistics.max is None:
            return _date_range_from_values(path, column_name)
        low = _clean_date(statistics.min)
        high = _clean_date(statistics.max)
        if low is None or high is None:
            return _date_range_from_values(path, column_name)
        starts.append(low)
        ends.append(high)
    if not starts:
        return _date_range_from_values(path, column_name)
    return min(starts), max(ends)


def _date_range_from_values(path: Path, column_name: str) -> tuple[str | None, str | None]:
    table = pq.read_table(path, columns=[column_name])
    values = [
        cleaned
        for value in table.column(column_name).to_pylist()
        if (cleaned := _clean_date(value)) is not None
    ]
    if not values:
        return None, None
    return min(values), max(values)


def _clean_date(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y%m%d")
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    text = str(value).strip()
    if not text:
        return None
    if "." in text:
        text = text.split(".", 1)[0]
    return text.replace("-", "").replace("/", "") or None


def _signature(
    stamps: list[tuple[str, int, int]],
    catalog_stamp: tuple[int, int] | None,
) -> str:
    identity = {
        "files": sorted(stamps),
        "asset_names": list(catalog_stamp) if catalog_stamp is not None else None,
    }
    encoded = json.dumps(identity, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _file_stamp(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_size, stat.st_mtime_ns
