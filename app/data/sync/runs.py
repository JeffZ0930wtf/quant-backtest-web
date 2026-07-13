from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


class SyncRunStatus(str, Enum):
    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"


@dataclass(frozen=True)
class SyncRunRecord:
    sync_id: str
    dataset: str
    status: SyncRunStatus
    request: dict[str, Any] = field(default_factory=dict)
    progress: dict[str, Any] = field(default_factory=dict)
    checkpoint: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""
    finished_at: str | None = None
    duration_seconds: float | None = None
    requested_count: int = 0
    row_count: int = 0
    success_count: int = 0
    skipped_count: int = 0
    empty_count: int = 0
    failed_count: int = 0
    errors: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "sync_id": self.sync_id,
            "dataset": self.dataset,
            "status": self.status.value,
            "request": self.request,
            "progress": self.progress,
            "checkpoint": self.checkpoint,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "duration_seconds": self.duration_seconds,
            "requested_count": self.requested_count,
            "row_count": self.row_count,
            "success_count": self.success_count,
            "skipped_count": self.skipped_count,
            "empty_count": self.empty_count,
            "failed_count": self.failed_count,
            "errors": self.errors,
            "warnings": self.warnings,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SyncRunRecord":
        return cls(
            sync_id=str(data["sync_id"]),
            dataset=str(data["dataset"]),
            status=SyncRunStatus(str(data["status"])),
            request=dict(data.get("request", {})),
            progress=dict(data.get("progress", {})),
            checkpoint=dict(data.get("checkpoint", {})),
            created_at=str(data.get("created_at", "")),
            finished_at=None if data.get("finished_at") is None else str(data.get("finished_at")),
            duration_seconds=None if data.get("duration_seconds") is None else float(data["duration_seconds"]),
            requested_count=int(data.get("requested_count", 0)),
            row_count=int(data.get("row_count", 0)),
            success_count=int(data.get("success_count", 0)),
            skipped_count=int(data.get("skipped_count", 0)),
            empty_count=int(data.get("empty_count", 0)),
            failed_count=int(data.get("failed_count", 0)),
            errors=list(data.get("errors", [])),
            warnings=[str(item) for item in data.get("warnings", [])],
        )


class SyncRunStore:
    def __init__(self, base_dir: Path) -> None:
        self.base_dir = Path(base_dir)
        self.sync_runs_dir = self.base_dir / "sync_runs"

    def save(self, record: SyncRunRecord) -> SyncRunRecord:
        self.sync_runs_dir.mkdir(parents=True, exist_ok=True)
        path = self.sync_runs_dir / f"{record.sync_id}.json"
        tmp_path = path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(record.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp_path, path)
        return record

    def list(self, limit: int = 20) -> list[SyncRunRecord]:
        if not self.sync_runs_dir.exists():
            return []
        records = [
            SyncRunRecord.from_dict(json.loads(path.read_text(encoding="utf-8")))
            for path in self.sync_runs_dir.glob("*.json")
            if path.is_file()
        ]
        records.sort(key=lambda record: record.created_at, reverse=True)
        return records[:limit]
