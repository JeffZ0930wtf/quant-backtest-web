from __future__ import annotations

import json
import os
import traceback
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from app.core.config import PROJECT_ROOT


class BacktestRunStatus(str, Enum):
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"


@dataclass(frozen=True)
class BacktestRunRecord:
    backtest_id: str
    strategy_name: str
    scope: dict[str, Any]
    status: BacktestRunStatus
    created_at: str
    started_at: str
    finished_at: str | None = None
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "backtest_id": self.backtest_id,
            "strategy_name": self.strategy_name,
            "scope": self.scope,
            "status": self.status.value,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "result": self.result,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BacktestRunRecord":
        return cls(
            backtest_id=data["backtest_id"],
            strategy_name=data["strategy_name"],
            scope=data["scope"],
            status=BacktestRunStatus(data["status"]),
            created_at=data["created_at"],
            started_at=data["started_at"],
            finished_at=data.get("finished_at"),
            result=data.get("result"),
            error=data.get("error"),
        )


@dataclass(frozen=True)
class BacktestRunSummary:
    backtest_id: str
    strategy_name: str
    status: BacktestRunStatus
    created_at: str
    finished_at: str | None
    total_return: float | None
    max_drawdown: float | None
    scope: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "backtest_id": self.backtest_id,
            "strategy_name": self.strategy_name,
            "status": self.status.value,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "total_return": self.total_return,
            "max_drawdown": self.max_drawdown,
            "scope": self.scope,
        }


class BacktestRunStore:
    def __init__(
        self,
        result_dir: str | os.PathLike[str],
        *,
        project_root: str | os.PathLike[str] | None = None,
    ) -> None:
        root = Path(project_root) if project_root is not None else PROJECT_ROOT
        base_dir = Path(result_dir)
        if not base_dir.is_absolute():
            base_dir = root / base_dir
        self.result_dir = base_dir
        self.backtests_dir = self.result_dir / "backtests"
        self.backtests_dir.mkdir(parents=True, exist_ok=True)

    def create(self, strategy_name: str, scope: dict[str, Any]) -> BacktestRunRecord:
        now = _utc_now()
        record = BacktestRunRecord(
            backtest_id=uuid.uuid4().hex,
            strategy_name=strategy_name,
            scope=scope,
            status=BacktestRunStatus.RUNNING,
            created_at=now,
            started_at=now,
        )
        self._write_record(record)
        return record

    def save_success(
        self,
        record: BacktestRunRecord,
        result: dict[str, Any],
    ) -> BacktestRunRecord:
        try:
            json.dumps(result)
        except TypeError as exc:
            return self.save_failure(record, exc)

        saved = BacktestRunRecord(
            backtest_id=record.backtest_id,
            strategy_name=record.strategy_name,
            scope=record.scope,
            status=BacktestRunStatus.SUCCESS,
            created_at=record.created_at,
            started_at=record.started_at,
            finished_at=_utc_now(),
            result=result,
            error=None,
        )
        self._write_record(saved)
        return saved

    def save_failure(
        self,
        record: BacktestRunRecord,
        error: BaseException | dict[str, Any],
    ) -> BacktestRunRecord:
        saved = BacktestRunRecord(
            backtest_id=record.backtest_id,
            strategy_name=record.strategy_name,
            scope=record.scope,
            status=BacktestRunStatus.FAILED,
            created_at=record.created_at,
            started_at=record.started_at,
            finished_at=_utc_now(),
            result=None,
            error=_error_to_dict(error),
        )
        self._write_record(saved)
        return saved

    def get(self, backtest_id: str) -> BacktestRunRecord:
        path = self._record_path(backtest_id)
        if not path.exists():
            raise FileNotFoundError(backtest_id)
        return BacktestRunRecord.from_dict(json.loads(path.read_text(encoding="utf-8")))

    def list(self, limit: int = 500, offset: int = 0) -> list[BacktestRunSummary]:
        records = [
            (
                BacktestRunRecord.from_dict(json.loads(path.read_text(encoding="utf-8"))),
                path.stat().st_mtime_ns,
            )
            for path in self.backtests_dir.glob("*.json")
        ]
        def _key(item: tuple[BacktestRunRecord, int]) -> tuple[datetime, datetime, int]:
            record, mtime = item
            return (_parse_ts(record.created_at), _parse_ts(record.finished_at), mtime)

        records.sort(key=_key, reverse=True)
        selected = records[offset : offset + limit]
        return [self._to_summary(record) for record, _ in selected]

    def _to_summary(self, record: BacktestRunRecord) -> BacktestRunSummary:
        metrics = record.result.get("metrics", {}) if record.result else {}
        return BacktestRunSummary(
            backtest_id=record.backtest_id,
            strategy_name=record.strategy_name,
            status=record.status,
            created_at=record.created_at,
            finished_at=record.finished_at,
            total_return=_safe_float(metrics.get("total_return")),
            max_drawdown=_safe_float(metrics.get("max_drawdown")),
            scope=dict(record.scope or {}),
        )

    def _write_record(self, record: BacktestRunRecord) -> None:
        path = self._record_path(record.backtest_id)
        tmp_path = path.with_suffix(".tmp")
        tmp_path.write_text(
            # ensure_ascii=True：文件保证是纯 ASCII，任何默认编码读取都不会坏
            # （Windows 中文环境下 read_text() 默认 cp936 会把 UTF-8 里的反斜杠吃掉）。
            json.dumps(record.to_dict(), ensure_ascii=True, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp_path, path)

    def _record_path(self, backtest_id: str) -> Path:
        return self.backtests_dir / f"{backtest_id}.json"


def _parse_ts(value: str | None) -> datetime:
    """把 ISO 时间串解析成 datetime；解析不了就给最早时间，避免排序抛错。"""

    if not value:
        return datetime.min.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _utc_now() -> str:
    # 固定到微秒，字符串宽度一致，字典序才等于时间序（否则 "…:33+00:00" 会排在
    # "…:33.1+00:00" 之后）。
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _error_to_dict(error: BaseException | dict[str, Any]) -> dict[str, Any]:
    if isinstance(error, dict):
        return {
            "type": str(error.get("type", "Error")),
            "message": str(error.get("message", "")),
            "traceback": error.get("traceback"),
        }
    return {
        "type": type(error).__name__,
        "message": str(error),
        "traceback": "".join(traceback.format_exception(error)),
    }


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
