from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.strategy_runtime import loader


_CONFIGURATION_ID = re.compile(r"^cfg_[0-9a-f]{32}$")
_REVISION = re.compile(r"^[0-9a-f]{64}$")


class HistoricalConfigurationNotFound(ValueError):
    pass


class HistoricalConfigurationReader:
    """Read only the legacy configuration JSON without resolving executable code."""

    def __init__(self, *, strategy_dir: str | Path | None = None) -> None:
        self.strategy_dir = Path(strategy_dir) if strategy_dir is not None else Path(loader.STRATEGY_DIR)
        self.versions_dir = self.strategy_dir / ".qbw" / "versions"

    def list(self) -> list[dict[str, Any]]:
        if not self.versions_dir.is_dir():
            return []
        records: list[dict[str, Any]] = []
        for directory in self.versions_dir.iterdir():
            if not directory.is_dir() or not _CONFIGURATION_ID.fullmatch(directory.name):
                continue
            try:
                records.append(self.get(directory.name))
            except (HistoricalConfigurationNotFound, OSError, ValueError):
                continue
        records.sort(key=lambda item: (str(item.get("created_at", "")), str(item.get("configuration_id", ""))), reverse=True)
        return records

    def get(self, configuration_id: str, revision: str | None = None) -> dict[str, Any]:
        root = self._configuration_root(configuration_id)
        if revision is None:
            latest_path = root / "latest.json"
            if not latest_path.is_file():
                raise HistoricalConfigurationNotFound("Strategy configuration not found")
            try:
                latest = json.loads(latest_path.read_text(encoding="utf-8"))
                revision = latest["revision"]
            except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
                raise ValueError("Historical configuration metadata is invalid") from exc
        if not isinstance(revision, str) or not _REVISION.fullmatch(revision):
            raise ValueError("Historical configuration revision is invalid")
        path = root / "revisions" / f"{revision}.json"
        if not path.is_file():
            raise HistoricalConfigurationNotFound("Strategy configuration revision not found")
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError("Historical configuration record is invalid") from exc
        if not isinstance(record, dict) or record.get("configuration_id") != configuration_id or record.get("revision") != revision:
            raise ValueError("Historical configuration record identity is invalid")
        return record

    def versions(self, configuration_id: str) -> list[dict[str, Any]]:
        root = self._configuration_root(configuration_id)
        directory = root / "revisions"
        if not directory.is_dir():
            raise HistoricalConfigurationNotFound("Strategy configuration not found")
        records: list[dict[str, Any]] = []
        for path in directory.glob("*.json"):
            if not _REVISION.fullmatch(path.stem):
                continue
            try:
                records.append(self.get(configuration_id, path.stem))
            except (HistoricalConfigurationNotFound, OSError, ValueError):
                continue
        records.sort(key=lambda item: (str(item.get("created_at", "")), str(item.get("revision", ""))), reverse=True)
        return records

    def _configuration_root(self, configuration_id: str) -> Path:
        if not isinstance(configuration_id, str) or not _CONFIGURATION_ID.fullmatch(configuration_id):
            raise ValueError("Historical configuration identifier is invalid")
        return self.versions_dir / configuration_id


__all__ = ["HistoricalConfigurationNotFound", "HistoricalConfigurationReader"]

