"""本地行情覆盖索引：每只标的的起止日期、K 线数、文件大小。

为什么需要它：``data/stock/daily/code=*/data.parquet`` 有几千个文件，
逐个 ``read_parquet`` 加起来要几十秒。这里只读 parquet 的 **元数据**
（行组统计里的 min/max），一次扫描后按文件大小与修改时间缓存，
文件更新时自动重建。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from app.data.inventory import InventorySnapshot, scan_inventory


DEFAULT_ASSET_TYPE = "stock"
CACHE_NAME = "_coverage_index.json"
CACHE_VERSION = 2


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


def _asset_ranges(snapshot: InventorySnapshot, asset_type: str) -> List[AssetRange]:
    return [
        AssetRange(
            code=entry.code,
            start=entry.start_date,
            end=entry.end_date,
            bars=entry.rows,
            bytes=entry.size,
        )
        for entry in snapshot.entries
        if entry.asset_type == asset_type
        and entry.kind == "daily"
        and entry.code is not None
        and entry.rows is not None
        and entry.start_date is not None
        and entry.end_date is not None
    ]


def scan_dataset(base_dir: Path, asset_type: str = DEFAULT_ASSET_TYPE) -> List[AssetRange]:
    """Return daily file summaries from the shared Parquet inventory."""
    return _asset_ranges(scan_inventory(base_dir), asset_type)


class CoverageIndex:
    """带磁盘缓存的覆盖索引。"""

    def __init__(self, data_dir: str | Path) -> None:
        self.data_dir = Path(data_dir)
        self.cache_path = self.data_dir / CACHE_NAME

    # ------------------------------------------------------------ 缓存
    def _signature(self, snapshot: InventorySnapshot | None = None) -> Dict[str, Any]:
        current = snapshot or scan_inventory(self.data_dir)
        return {"inventory": current.signature, "version": CACHE_VERSION}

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
        snapshot = scan_inventory(self.data_dir, refresh=True)
        names = self._load_names()
        datasets: Dict[str, List[Dict[str, Any]]] = {}
        for asset_type in ("stock", "etf", "index"):
            rows = []
            for item in _asset_ranges(snapshot, asset_type):
                payload = item.to_dict()
                payload["name"] = names.get(item.code, "")
                rows.append(payload)
            datasets[asset_type] = rows
        payload = {
            "version": CACHE_VERSION,
            "generated_at": _now(),
            "signature": self._signature(snapshot),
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
