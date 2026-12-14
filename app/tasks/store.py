from __future__ import annotations

import json
import os
import tempfile
import threading
from copy import deepcopy
from pathlib import Path
from typing import Any

from .models import TaskPersistenceError, TaskRecord, TaskValidationError, validate_task_id


_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(directory: Path) -> threading.RLock:
    key = str(directory.resolve())
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _LOCKS[key] = lock
        return lock


class TaskStore:
    """Atomic JSON storage limited to results/tasks; it never reads legacy stores."""

    def __init__(self, result_dir: str | os.PathLike[str]) -> None:
        self.result_dir = Path(result_dir).expanduser().absolute()
        self.tasks_dir = self.result_dir / "tasks"
        self._lock = _lock_for(self.tasks_dir)

    def path_for(self, task_id: str) -> Path:
        return self.tasks_dir / f"{validate_task_id(task_id)}.json"

    def read(self, task_id: str) -> tuple[TaskRecord, dict[str, Any]] | None:
        path = self.path_for(task_id)
        try:
            with self._lock:
                if not path.is_file():
                    return None
                document = json.loads(path.read_text(encoding="utf-8"))
                record = TaskRecord.from_document(document)
                if record.task_id != task_id:
                    raise TaskValidationError("Stored task identifier does not match its file")
                return record, deepcopy(record._owner)
        except (OSError, json.JSONDecodeError, TaskValidationError) as exc:
            raise TaskPersistenceError("Task record could not be read") from exc

    def load_all(self) -> list[tuple[TaskRecord, dict[str, Any]]]:
        if not self.tasks_dir.exists():
            return []
        records: list[tuple[TaskRecord, dict[str, Any]]] = []
        try:
            with self._lock:
                for path in self.tasks_dir.glob("*.json"):
                    task_id = validate_task_id(path.stem)
                    document = json.loads(path.read_text(encoding="utf-8"))
                    record = TaskRecord.from_document(document)
                    if record.task_id != task_id:
                        raise TaskValidationError("Stored task identifier does not match its file")
                    records.append((record, deepcopy(record._owner)))
        except (OSError, json.JSONDecodeError, TaskValidationError) as exc:
            raise TaskPersistenceError("Task records could not be listed") from exc
        return records

    def save(
        self,
        record: TaskRecord,
        owner: dict[str, Any],
        *,
        expected_owner_id: str | None,
        create: bool = False,
    ) -> None:
        path = self.path_for(record.task_id)
        try:
            self.tasks_dir.mkdir(parents=True, exist_ok=True)
            document = record.to_dict()
            document["_owner"] = deepcopy(owner)
            payload = (json.dumps(document, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2) + "\n")
            with self._lock:
                if path.exists():
                    if create:
                        raise TaskPersistenceError("Task identifier already exists")
                    if expected_owner_id is not None:
                        previous = json.loads(path.read_text(encoding="utf-8"))
                        current_owner = previous.get("_owner") if isinstance(previous, dict) else None
                        if not isinstance(current_owner, dict) or current_owner.get("instance_id") != expected_owner_id:
                            raise TaskPersistenceError("Task record changed owners")
                elif not create:
                    raise TaskPersistenceError("Task record no longer exists")

                temporary_name: str | None = None
                try:
                    with tempfile.NamedTemporaryFile(
                        mode="w", encoding="utf-8", dir=self.tasks_dir, prefix=f".{record.task_id}.",
                        suffix=".tmp", delete=False,
                    ) as temporary:
                        temporary_name = temporary.name
                        temporary.write(payload)
                        temporary.flush()
                        os.fsync(temporary.fileno())
                    os.chmod(temporary_name, 0o600)
                    os.replace(temporary_name, path)
                    temporary_name = None
                finally:
                    if temporary_name is not None:
                        try:
                            os.unlink(temporary_name)
                        except OSError:
                            pass
        except TaskPersistenceError:
            raise
        except (OSError, TypeError, ValueError) as exc:
            raise TaskPersistenceError("Task record could not be saved") from exc
