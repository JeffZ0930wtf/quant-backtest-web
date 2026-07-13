from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from app.data.storage.parquet_store import MarketDataStore


@dataclass(frozen=True)
class DataManifestEntry:
    first: str
    last: str
    count: int
    updated_at: str

    def to_dict(self) -> dict[str, object]:
        return {
            "first": self.first,
            "last": self.last,
            "count": self.count,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> "DataManifestEntry":
        return cls(
            first=str(data["first"]),
            last=str(data["last"]),
            count=int(data["count"]),
            updated_at=str(data["updated_at"]),
        )


@dataclass(frozen=True)
class DataManifest:
    manifest_version: int = 1
    schema_version: int = 1
    updated_at: str | None = None
    assets: dict[str, dict[str, DataManifestEntry]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "manifest_version": self.manifest_version,
            "schema_version": self.schema_version,
            "updated_at": self.updated_at,
            "assets": {
                code: {dataset: entry.to_dict() for dataset, entry in datasets.items()}
                for code, datasets in self.assets.items()
            },
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> "DataManifest":
        assets = {
            str(code): {
                str(dataset): DataManifestEntry.from_dict(entry)
                for dataset, entry in dict(datasets).items()
            }
            for code, datasets in dict(data.get("assets", {})).items()
        }
        return cls(
            manifest_version=int(data.get("manifest_version", 1)),
            schema_version=int(data.get("schema_version", 1)),
            updated_at=data.get("updated_at") if data.get("updated_at") is None else str(data.get("updated_at")),
            assets=assets,
        )


class DataManifestService:
    def __init__(self, store: MarketDataStore) -> None:
        self.store = store
        self.manifest_path = self.store.base_dir / "manifest.json"

    def load(self) -> DataManifest:
        if not self.manifest_path.exists():
            return DataManifest()
        return DataManifest.from_dict(json.loads(self.manifest_path.read_text(encoding="utf-8")))

    def save(self, manifest: DataManifest) -> None:
        self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
        payload = DataManifest(
            manifest_version=manifest.manifest_version,
            schema_version=manifest.schema_version,
            updated_at=_utc_now(),
            assets=manifest.assets,
        )
        tmp_path = self.manifest_path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(payload.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp_path, self.manifest_path)

    def update_asset_dataset(self, code: str, dataset: str, path: Path) -> DataManifestEntry:
        manifest = self.load()
        entry = self._entry_from_path(path)
        assets = _copy_assets(manifest.assets)
        assets.setdefault(code, {})[dataset] = entry
        self.save(DataManifest(assets=assets))
        return entry

    def rebuild(self) -> DataManifest:
        assets: dict[str, dict[str, DataManifestEntry]] = {}
        for path in sorted((self.store.base_dir / "stock" / "daily").glob("code=*/data.parquet")):
            code = path.parent.name.removeprefix("code=")
            assets.setdefault(code, {})["daily"] = self._entry_from_path(path)
        for path in sorted((self.store.base_dir / "stock" / "daily_basic").glob("code=*/data.parquet")):
            code = path.parent.name.removeprefix("code=")
            assets.setdefault(code, {})["daily_basic"] = self._entry_from_path(path)
        manifest = DataManifest(assets=assets)
        self.save(manifest)
        return self.load()

    def covers_range(self, code: str, dataset: str, start_date: str, end_date: str) -> bool:
        entry = self.load().assets.get(code, {}).get(dataset)
        if entry is None:
            return False
        return entry.first <= start_date and entry.last >= end_date

    def has_trade_date(self, code: str, dataset: str, trade_date: str) -> bool:
        path = self._dataset_path(code, dataset)
        if not path.exists():
            return False
        data = pd.read_parquet(path, columns=["trade_date"])
        return trade_date in set(data["trade_date"].astype(str))

    def begin_batch(self) -> "DataManifestBatch":
        return DataManifestBatch(self)

    def _entry_from_path(self, path: Path) -> DataManifestEntry:
        data = pd.read_parquet(path, columns=["trade_date"])
        data["trade_date"] = data["trade_date"].astype(str)
        return DataManifestEntry(
            first=str(data["trade_date"].min()),
            last=str(data["trade_date"].max()),
            count=len(data),
            updated_at=_utc_now(),
        )

    def _dataset_path(self, code: str, dataset: str) -> Path:
        if dataset == "daily":
            return self.store.daily_bars_path("stock", code)
        if dataset == "daily_basic":
            return self.store.daily_basic_path(code)
        msg = f"Unsupported manifest dataset: {dataset}"
        raise ValueError(msg)


class DataManifestBatch:
    def __init__(self, service: DataManifestService) -> None:
        self.service = service
        self.assets = _copy_assets(service.load().assets)

    def update_asset_dataset(self, code: str, dataset: str, path: Path) -> DataManifestEntry:
        entry = self.service._entry_from_path(path)
        self.assets.setdefault(code, {})[dataset] = entry
        return entry

    def commit(self) -> DataManifest:
        manifest = DataManifest(assets=self.assets)
        self.service.save(manifest)
        return self.service.load()


def _copy_assets(
    assets: dict[str, dict[str, DataManifestEntry]],
) -> dict[str, dict[str, DataManifestEntry]]:
    return {code: dict(datasets) for code, datasets in assets.items()}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()
