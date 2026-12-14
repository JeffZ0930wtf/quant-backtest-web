from __future__ import annotations

import os
import re
import socket
import sys
import threading
import uuid
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from app.core.config import PROJECT_ROOT

from .models import (
    TASK_KINDS,
    TASK_STATUSES,
    TaskNotFoundError,
    TaskOwnershipError,
    TaskPersistenceError,
    TaskRecord,
    TaskTransitionError,
    TaskValidationError,
    sanitize_error,
    validate_kind,
    validate_message,
    validate_public_dict,
    validate_reference,
    validate_task_id,
)
from .store import TaskStore


OwnerProbe = Callable[[dict[str, Any]], bool | None]
Clock = Callable[[], datetime]
IdFactory = Callable[[], str]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_utc(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise TaskValidationError("Task clock must return a timezone-aware datetime")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _linux_process_identity(pid: int) -> str | None:
    if not sys.platform.startswith("linux"):
        return None
    raw = Path(f"/proc/{pid}/stat").read_bytes()
    # The command field is parenthesized and may contain spaces or parentheses.
    closing = raw.rfind(b")")
    if closing < 0:
        return None
    fields_from_state = raw[closing + 1 :].split()
    # /proc stat field 22 (starttime), with field 3 at index zero here.
    if len(fields_from_state) <= 19:
        return None
    try:
        return fields_from_state[19].decode("ascii")
    except UnicodeDecodeError:
        return None


def _default_owner_probe(owner: dict[str, Any], current_host: str) -> bool | None:
    if owner.get("host") != current_host:
        return None
    pid = owner.get("pid")
    expected_identity = owner.get("process_identity")
    if type(pid) is not int or pid <= 0 or not isinstance(expected_identity, str):
        return None
    if not sys.platform.startswith("linux"):
        return None
    try:
        identity = _linux_process_identity(pid)
    except FileNotFoundError:
        return False
    except OSError:
        return None
    if identity is None:
        return None
    # A live PID with a different start marker is a reused PID, not the owner.
    return identity == expected_identity


def _new_owner(instance_id_factory: IdFactory) -> dict[str, Any]:
    host = socket.gethostname()
    pid = os.getpid()
    try:
        identity = _linux_process_identity(pid)
    except OSError:
        identity = None
    return {
        "host": host,
        "pid": pid,
        "process_identity": identity,
        "instance_id": str(instance_id_factory()),
    }


class TaskService:
    """Owns task state transitions and persists only compact task records."""

    def __init__(
        self,
        result_dir: str | os.PathLike[str],
        *,
        owner_probe: OwnerProbe | None = None,
        clock: Clock | None = None,
        id_factory: IdFactory | None = None,
        owner_id_factory: IdFactory | None = None,
    ) -> None:
        base = Path(result_dir).expanduser()
        if not base.is_absolute():
            base = Path(PROJECT_ROOT) / base
        self.result_dir = base.absolute()
        self._store = TaskStore(self.result_dir)
        self._clock = clock or _utc_now
        self._id_factory = id_factory or (lambda: uuid.uuid4().hex)
        self._owner = _new_owner(owner_id_factory or (lambda: uuid.uuid4().hex))
        self._owner_probe = owner_probe
        self._lock = threading.RLock()
        self._memory: dict[str, TaskRecord] = {}
        self._memory_only: set[str] = set()

    def _timestamp(self) -> str:
        return _iso_utc(self._clock())

    def _probe_owner(self, owner: dict[str, Any]) -> bool | None:
        if self._owner_probe is None:
            return _default_owner_probe(owner, self._owner["host"])
        try:
            result = self._owner_probe(dict(owner))
        except Exception:
            return None
        return result if result is True or result is False else None

    def create(
        self,
        kind: str,
        input_snapshot: dict[str, Any],
        *,
        persist: bool = True,
        legacy_ref: dict[str, Any] | None = None,
        task_id: str | None = None,
        progress_message: str = "",
    ) -> TaskRecord:
        safe_kind = validate_kind(kind)
        safe_input = validate_public_dict(input_snapshot, label="input_snapshot")
        safe_legacy_ref = validate_reference(legacy_ref, label="legacy_ref")
        safe_progress_message = validate_message(progress_message)
        if type(persist) is not bool:
            raise TaskValidationError("persist must be a boolean")
        with self._lock:
            if task_id is None:
                safe_task_id = validate_task_id(str(self._id_factory()))
            else:
                safe_task_id = validate_task_id(task_id)
                try:
                    existing = self._read_record(safe_task_id)
                except TaskNotFoundError:
                    existing = None
                if existing is not None:
                    if existing.kind != safe_kind or existing.input_snapshot != safe_input:
                        raise TaskValidationError("Task identifier conflicts with an existing task")
                    return deepcopy(existing)
            task_id = safe_task_id
            created_at = self._timestamp()
            record = TaskRecord(
                schema_version=1,
                task_id=task_id,
                kind=safe_kind,
                status="queued",
                created_at=created_at,
                started_at=None,
                finished_at=None,
                progress={"done": 0, "total": None, "message": safe_progress_message},
                input_snapshot=safe_input,
                result_ref=None,
                summary=None,
                error=None,
                legacy_ref=safe_legacy_ref,
                _owner=dict(self._owner),
            )
            if persist:
                self._store.save(record, self._owner, expected_owner_id=None, create=True)
            self._memory[task_id] = record
            if not persist:
                self._memory_only.add(task_id)
            return deepcopy(record)

    def bind_legacy_ref(self, task_id: str, legacy_ref: dict[str, Any]) -> TaskRecord:
        safe_legacy_ref = validate_reference(legacy_ref, label="legacy_ref")

        def transition(record: TaskRecord) -> TaskRecord:
            if record.status != "running":
                raise TaskTransitionError("A legacy reference can be bound only to a running task")
            if record.legacy_ref is not None:
                if record.legacy_ref == safe_legacy_ref:
                    return record
                raise TaskTransitionError("A task legacy reference can be bound only once")
            return replace(record, legacy_ref=safe_legacy_ref)

        return self._mutate(task_id, transition)

    def start(self, task_id: str) -> TaskRecord:
        def transition(record: TaskRecord) -> TaskRecord:
            if record.status != "queued":
                raise TaskTransitionError("Only queued tasks can be started")
            return replace(record, status="running", started_at=self._timestamp())

        return self._mutate(task_id, transition)

    def progress(self, task_id: str, done: int, total: int | None = None, message: str = "") -> TaskRecord:
        if type(done) is not int or done < 0:
            raise TaskValidationError("done must be a nonnegative integer")
        if total is not None and (type(total) is not int or total < 0):
            raise TaskValidationError("total must be null or a nonnegative integer")
        if total is not None and total < done:
            raise TaskValidationError("total cannot be below done")
        safe_message = validate_message(message)

        def transition(record: TaskRecord) -> TaskRecord:
            if record.status != "running":
                raise TaskTransitionError("Progress is valid only for running tasks")
            if done < record.progress["done"]:
                raise TaskValidationError("Progress cannot move backwards")
            return replace(record, progress={"done": done, "total": total, "message": safe_message})

        return self._mutate(task_id, transition)

    def succeed(
        self,
        task_id: str,
        *,
        result_ref: dict[str, Any] | None = None,
        summary: dict[str, Any] | None = None,
        final_message: str | None = None,
    ) -> TaskRecord:
        safe_result_ref = validate_reference(result_ref, label="result_ref")
        safe_summary = None if summary is None else validate_public_dict(summary, label="summary")
        safe_final_message = None if final_message is None else validate_message(final_message)

        def transition(record: TaskRecord) -> TaskRecord:
            if record.status == "succeeded":
                return record
            if record.status not in {"queued", "running"}:
                raise TaskTransitionError("Task is already in a different terminal state")
            return replace(
                record,
                status="succeeded",
                finished_at=self._timestamp(),
                result_ref=safe_result_ref,
                summary=safe_summary,
                error=None,
                progress=(
                    record.progress
                    if safe_final_message is None
                    else {
                        "done": record.progress["done"],
                        "total": record.progress["total"],
                        "message": safe_final_message,
                    }
                ),
            )

        return self._mutate(task_id, transition)

    def interrupt(self, task_id: str, error: dict[str, Any]) -> TaskRecord:
        safe_error = sanitize_error(error)

        def transition(record: TaskRecord) -> TaskRecord:
            if record.status == "interrupted":
                return record
            if record.status not in {"queued", "running"}:
                raise TaskTransitionError("Only active tasks can be interrupted")
            return replace(
                record,
                status="interrupted",
                finished_at=self._timestamp(),
                result_ref=None,
                summary=None,
                error=safe_error,
            )

        return self._mutate(task_id, transition)

    def fail(self, task_id: str, error: BaseException | dict[str, Any]) -> TaskRecord:
        safe_error = sanitize_error(error)

        def transition(record: TaskRecord) -> TaskRecord:
            if record.status == "failed":
                return record
            if record.status not in {"queued", "running"}:
                raise TaskTransitionError("Task is already in a different terminal state")
            return replace(
                record,
                status="failed",
                finished_at=self._timestamp(),
                result_ref=None,
                summary=None,
                error=safe_error,
            )

        return self._mutate(task_id, transition)

    def _read_record(self, task_id: str) -> TaskRecord:
        task_id = validate_task_id(task_id)
        if task_id in self._memory_only:
            record = self._memory.get(task_id)
            if record is not None:
                return record
        loaded = self._store.read(task_id)
        if loaded is None:
            self._memory.pop(task_id, None)
            raise TaskNotFoundError("Task not found")
        record, _owner = loaded
        self._memory[task_id] = record
        return record

    def _mutate(self, task_id: str, transition: Callable[[TaskRecord], TaskRecord]) -> TaskRecord:
        task_id = validate_task_id(task_id)
        with self._lock:
            memory_only = task_id in self._memory_only
            if memory_only:
                record = self._memory.get(task_id)
                if record is None:
                    raise TaskNotFoundError("Task not found")
                owner = dict(record._owner)
            else:
                loaded = self._store.read(task_id)
                if loaded is None:
                    raise TaskNotFoundError("Task not found")
                record, owner = loaded
                self._memory[task_id] = record
            if owner.get("instance_id") != self._owner["instance_id"]:
                raise TaskOwnershipError("Task is owned by another service instance")
            updated = transition(record)
            if not memory_only:
                self._store.save(
                    updated,
                    owner,
                    expected_owner_id=self._owner["instance_id"],
                )
            self._memory[task_id] = updated
            return deepcopy(updated)

    def get(self, task_id: str) -> TaskRecord:
        with self._lock:
            return deepcopy(self._read_record(task_id))

    def list(
        self,
        *,
        kind: str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[TaskRecord]:
        if kind is not None:
            validate_kind(kind)
        if status is not None and (not isinstance(status, str) or status not in TASK_STATUSES):
            raise TaskValidationError("Invalid task status")
        if type(limit) is not int or not 1 <= limit <= 500:
            raise TaskValidationError("limit must be between 1 and 500")
        with self._lock:
            records = {record.task_id: record for record, _owner in self._store.load_all()}
            for task_id in self._memory_only:
                record = self._memory.get(task_id)
                if record is not None:
                    records[task_id] = record
            selected = [
                record for record in records.values()
                if (kind is None or record.kind == kind) and (status is None or record.status == status)
            ]
            selected.sort(key=lambda record: (record.created_at, record.task_id), reverse=True)
            return [deepcopy(record) for record in selected[:limit]]

    def reconcile_interrupted(self) -> list[str]:
        changed: list[str] = []
        with self._lock:
            for record, owner in self._store.load_all():
                if record.schema_version != 1 or record.status not in {"queued", "running"}:
                    continue
                if owner.get("host") != self._owner.get("host"):
                    continue
                if owner.get("instance_id") == self._owner.get("instance_id"):
                    continue
                if self._probe_owner(owner) is not False:
                    continue
                interrupted = replace(
                    record,
                    status="interrupted",
                    finished_at=self._timestamp(),
                    error={"code": "owner_interrupted", "message": "Task owner is no longer active."},
                )
                owner_id = owner.get("instance_id")
                if not isinstance(owner_id, str):
                    continue
                self._store.save(interrupted, owner, expected_owner_id=owner_id)
                self._memory[record.task_id] = interrupted
                changed.append(record.task_id)
        return changed
