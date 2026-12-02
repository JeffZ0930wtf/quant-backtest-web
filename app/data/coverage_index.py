"""本地行情覆盖索引：每只标的的起止日期、K 线数、文件大小。

为什么需要它：``data/stock/daily/code=*/data.parquet`` 有几千个文件，
逐个 ``read_parquet`` 加起来要几十秒。这里只读 parquet 的 **元数据**
（行组统计里的 min/max），一次扫描几百毫秒，并把结果缓存成 JSON，
目录文件数变化时自动重建。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

import pyarrow.parquet as pq

DEFAULT_ASSET_TYPE = "stock"
CACHE_NAME = "_coverage_index.json"
CACHE_VERSION = 1


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _clean_date(value: Any) -> str:
    text = str(value or "").strip()
    if "." in text:
        text = text.split(".", 1)[0]
    return text.replace("-", "")


@dataclass(frozen=True)
class AssetRange:
    """一只标的的覆盖区间。"""

    code: str
    start: str
    end: str
    bars: int
    bytes: int

    def to_dict(self) -> Dict[str, Any]:
        return {"code": self.code, "start": self.start, "end": self.end, "bars": self.bars, "bytes": self.bytes}


def _read_range(path: Path) -> Optional[tuple[str, str, int]]:
    """返回 ``(start, end, bars)``；读不出来返回 ``None``。"""
    try:
        parquet = pq.ParquetFile(path)
        total = parquet.metadata.num_rows
        if not total:
            return None
        names = list(parquet.schema.names)
        if "trade_date" not in names:
            return None
        position = names.index("trade_date")
        start: Optional[str] = None
        end: Optional[str] = None
        for group in range(parquet.metadata.num_row_groups):
            statistics = parquet.metadata.row_group(group).column(position).statistics
            if statistics is None or statistics.min is None or statistics.max is None:
                break
            low = _clean_date(statistics.min)
            high = _clean_date(statistics.max)
            start = low if start is None or low < start else start
            end = high if end is None or high > end else end
        if start is None or end is None:
            return None
        return start, end, total
    except Exception:  # 损坏/空文件不该让整个索引失败
        return None


def _fallback_range(path: Path) -> Optional[tuple[str, str, int]]:
    try:
        table = pq.read_table(path, columns=["trade_date"])
        values = [_clean_date(item) for item in table.column("trade_date").to_pylist() if item]
        if not values:
            return None
        return min(values), max(values), len(values)
    except Exception:
        return None


def scan_dataset(base_dir: Path, asset_type: str = DEFAULT_ASSET_TYPE) -> List[AssetRange]:
    root = Path(base_dir) / asset_type / "daily"
    if not root.exists():
        return []
    rows: List[AssetRange] = []
    for entry in sorted(root.iterdir()):
        if not entry.is_dir() or not entry.name.startswith("code="):
            continue
        code = entry.name.split("=", 1)[1]
        path = entry / "data.parquet"
        if not path.exists():
            continue
        info = _read_range(path) or _fallback_range(path)
        if info is None:
            continue
        start, end, bars = info
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        rows.append(AssetRange(code=code, start=start, end=end, bars=bars, bytes=size))
    return rows


class CoverageIndex:
    """带磁盘缓存的覆盖索引。"""

    def __init__(self, data_dir: str | Path) -> None:
        self.data_dir = Path(data_dir)
        self.cache_path = self.data_dir / CACHE_NAME

    # ------------------------------------------------------------ 缓存
    def _signature(self) -> Dict[str, Any]:
        counts = {}
        for asset_type in ("stock", "etf", "index"):
            root = self.data_dir / asset_type / "daily"
            counts[asset_type] = len([p for p in root.iterdir() if p.is_dir()]) if root.exists() else 0
        names_file = self.data_dir / "asset_names.json"
        names_stamp = None
        try:
            stat = names_file.stat()
            names_stamp = [stat.st_size, stat.st_mtime_ns]
        except OSError:
            names_stamp = None
        return {"counts": counts, "names": names_stamp, "version": CACHE_VERSION}

    def _read_cache(self) -> Optional[Dict[str, Any]]:
        if not self.cache_path.exists():
            return None
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if payload.get("signature") != self._signature():
            return None
        return payload

    def _write_cache(self, payload: Dict[str, Any]) -> None:
        temp = self.cache_path.with_suffix(".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, self.cache_path)

    # ------------------------------------------------------------ 索引
    def build(self) -> Dict[str, Any]:
        names = self._load_names()
        datasets: Dict[str, List[Dict[str, Any]]] = {}
        for asset_type in ("stock", "etf", "index"):
            rows = []
            for item in scan_dataset(self.data_dir, asset_type):
                payload = item.to_dict()
                payload["name"] = names.get(item.code, "")
                rows.append(payload)
            datasets[asset_type] = rows
        payload = {
            "version": CACHE_VERSION,
            "generated_at": _now(),
            "signature": self._signature(),
            "datasets": datasets,
        }
        try:
            self._write_cache(payload)
        except OSError:
            pass
        return payload

    def _load_names(self) -> Dict[str, str]:
        """名称表（``data/asset_names.json``）；失败时退化为空名字。"""
        try:
            from app.assets.catalog import load_catalog

            return {code: meta.name for code, meta in load_catalog(self.data_dir).items()}
        except Exception:
            return {}

    def load(self, *, refresh: bool = False) -> Dict[str, Any]:
        if not refresh:
            cached = self._read_cache()
            if cached is not None:
                return cached
        return self.build()

    # ------------------------------------------------------------ 查询
    def summary(self, payload: Dict[str, Any], asset_type: str = DEFAULT_ASSET_TYPE) -> Dict[str, Any]:
        rows = payload.get("datasets", {}).get(asset_type, [])
        if not rows:
            return {"asset_type": asset_type, "assets": 0, "bars": 0, "bytes": 0, "start": None, "end": None}
        starts = [row["start"] for row in rows if row.get("start")]
        ends = [row["end"] for row in rows if row.get("end")]
        return {
            "asset_type": asset_type,
            "assets": len(rows),
            "bars": sum(int(row.get("bars") or 0) for row in rows),
            "bytes": sum(int(row.get("bytes") or 0) for row in rows),
            "start": min(starts) if starts else None,
            "end": max(ends) if ends else None,
        }

    def query(
        self,
        payload: Dict[str, Any],
        *,
        asset_type: str = DEFAULT_ASSET_TYPE,
        keyword: str = "",
        limit: int = 200,
        offset: int = 0,
        order: str = "code",
        descending: bool = False,
    ) -> Dict[str, Any]:
        rows: Sequence[Dict[str, Any]] = payload.get("datasets", {}).get(asset_type, [])
        wanted = str(keyword or "").strip().lower()
        if wanted:
            rows = [
                row
                for row in rows
                if wanted in str(row.get("code", "")).lower() or wanted in str(row.get("name", "")).lower()
            ]
        reverse = bool(descending)
        if order in ("bars", "bytes"):
            rows = sorted(rows, key=lambda row: int(row.get(order) or 0), reverse=reverse)
        elif order in ("start", "end"):
            rows = sorted(rows, key=lambda row: str(row.get(order) or ""), reverse=reverse)
        else:
            rows = sorted(rows, key=lambda row: str(row.get("code", "")), reverse=reverse)
        total = len(rows)
        start = max(0, int(offset))
        size = max(0, int(limit))
        page = list(rows[start : start + size]) if size else list(rows[start:])
        return {"total": total, "offset": start, "limit": size, "rows": page}
