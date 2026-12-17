from __future__ import annotations

import json
import re
from functools import lru_cache
from math import isfinite
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any


TASK_KINDS = frozenset({"backtest", "screen", "data_update", "signal"})
TASK_STATUSES = frozenset({"queued", "running", "succeeded", "failed", "interrupted"})
REFERENCE_KINDS = TASK_KINDS

_TASK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
_REFERENCE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_URL_AUTHORITY_CREDENTIALS = re.compile(r"(?i)\bhttps?://[^\s/]+@")
_URL_SECRET_QUERY = re.compile(
    r"(?i)[?&](?:access[_-]?token|api[_-]?key|client[_-]?secret|password|secret|token)=[^&#\s]+"
)
_INLINE_SECRET = re.compile(
    r"(?i)\b(?:access[_-]?token|api[_-]?key|authorization|client[_-]?secret|password|secret|token)\s*[:=]\s*\S+"
)
_BEARER_SECRET = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]+=*")
_SENSITIVE_KEY_PARTS = (
    "token",
    "secret",
    "password",
    "passwd",
    "credential",
    "authorization",
    "cookie",
    "header",
    "apikey",
    "privatekey",
    "rawstrategy",
    "strategysource",
    "strategycode",
    "sourcecode",
    "traceback",
)


class TaskError(Exception):
    """Base class for task lifecycle errors."""


class TaskNotFoundError(TaskError):
    pass


class TaskValidationError(TaskError, ValueError):
    pass


class TaskTransitionError(TaskError):
    pass


class TaskOwnershipError(TaskError):
    pass


class TaskPersistenceError(TaskError):
    pass


def validate_task_id(task_id: Any) -> str:
    if not isinstance(task_id, str) or not _TASK_ID.fullmatch(task_id):
        raise TaskValidationError("Invalid task identifier")
    return task_id


def validate_kind(kind: Any) -> str:
    if not isinstance(kind, str) or kind not in TASK_KINDS:
        raise TaskValidationError("Invalid task kind")
    return kind


@lru_cache(maxsize=512)
def is_sensitive_key(key: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", key.casefold())
    if any(part in normalized for part in _SENSITIVE_KEY_PARTS):
        return True
    return "env" in normalized or normalized in {"rawsource", "source"}


def _validate_public_value(value: Any, *, label: str, depth: int = 0) -> Any:
    if depth > 32:
        raise TaskValidationError(f"{label} is nested too deeply")
    if isinstance(value, dict):
        clean: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TaskValidationError(f"{label} keys must be strings")
            if is_sensitive_key(key):
                raise TaskValidationError(f"{label} contains a sensitive field")
            clean[key] = _validate_public_value(item, label=label, depth=depth + 1)
        return clean
    if isinstance(value, list):
        return [_validate_public_value(item, label=label, depth=depth + 1) for item in value]
    return validate_public_scalar(value, label=label)


def validate_public_scalar(value: Any, *, label: str) -> Any:
    if isinstance(value, str):
        if (
            _URL_AUTHORITY_CREDENTIALS.search(value)
            or _URL_SECRET_QUERY.search(value)
            or _INLINE_SECRET.search(value)
            or _BEARER_SECRET.search(value)
        ):
            raise TaskValidationError(f"{label} contains credential-like text")
        return value
    if value is None or type(value) in {bool, int} or (type(value) is float and isfinite(value)):
        return value
    raise TaskValidationError(f"{label} must contain only JSON-compatible values")


def validate_public_dict(value: Any, *, label: str) -> dict[str, Any]:
    """Accept nested JSON objects/lists and scalar JSON values as public metadata.

    Callers must first select domain-safe identifiers, version references, and
    display summaries. Environment values, credentials, raw headers, credential-
    bearing URLs, strategy source, and traceback content are rejected recursively.
    """
    if not isinstance(value, dict):
        raise TaskValidationError(f"{label} must be an object")
    clean = _validate_public_value(value, label=label)
    try:
        encoded = json.dumps(clean, allow_nan=False, ensure_ascii=False)
        return json.loads(encoded)
    except (TypeError, ValueError) as exc:
        raise TaskValidationError(f"{label} must contain only JSON-compatible values") from exc


def validate_reference(value: Any, *, label: str) -> dict[str, str] | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"kind", "id"}:
        raise TaskValidationError(f"{label} must contain kind and id")
    kind = value.get("kind")
    opaque_id = value.get("id")
    if not isinstance(kind, str) or kind not in REFERENCE_KINDS:
        raise TaskValidationError(f"{label} kind is invalid")
    if not isinstance(opaque_id, str) or not _REFERENCE_ID.fullmatch(opaque_id):
        raise TaskValidationError(f"{label} id must be an opaque identifier")
    return {"kind": kind, "id": opaque_id}


def validate_message(message: Any, *, label: str = "message", max_length: int = 500) -> str:
    if not isinstance(message, str) or len(message) > max_length:
        raise TaskValidationError(f"{label} must be a short string")
    if _URL_AUTHORITY_CREDENTIALS.search(message) or _URL_SECRET_QUERY.search(message):
        raise TaskValidationError(f"{label} contains credential-like text")
    if _INLINE_SECRET.search(message) or _BEARER_SECRET.search(message):
        raise TaskValidationError(f"{label} contains credential-like text")
    return message


def sanitize_error(error: BaseException | dict[str, Any]) -> dict[str, str]:
    if isinstance(error, BaseException):
        return {"type": type(error).__name__, "message": "Task failed"}
    if not isinstance(error, dict) or set(error) != {"code", "message"}:
        raise TaskValidationError("Error details must contain only code and message")
    code = error.get("code")
    message = error.get("message")
    if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", code):
        raise TaskValidationError("Error code is invalid")
    safe_message = validate_message(message, label="error message")
    return {"code": code, "message": safe_message}


@dataclass(frozen=True)
class TaskRecord:
    """Version 1 task record; input and summary values use public JSON metadata only."""

    schema_version: int
    task_id: str
    kind: str
    status: str
    created_at: str
    started_at: str | None
    finished_at: str | None
    progress: dict[str, Any]
    input_snapshot: dict[str, Any]
    result_ref: dict[str, str] | None = None
    summary: dict[str, Any] | None = None
    error: dict[str, str] | None = None
    legacy_ref: dict[str, str] | None = None
    _owner: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "task_id": self.task_id,
            "kind": self.kind,
            "status": self.status,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "progress": deepcopy(self.progress),
            "input_snapshot": deepcopy(self.input_snapshot),
            "result_ref": deepcopy(self.result_ref),
            "summary": deepcopy(self.summary),
            "error": deepcopy(self.error),
            "legacy_ref": deepcopy(self.legacy_ref),
        }

    @classmethod
    def from_document(cls, document: dict[str, Any]) -> "TaskRecord":
        required = {
            "schema_version", "task_id", "kind", "status", "created_at", "started_at", "finished_at",
            "progress", "input_snapshot", "result_ref", "summary", "error", "legacy_ref", "_owner",
        }
        if not isinstance(document, dict) or set(document) != required:
            raise TaskValidationError("Stored task record has an invalid shape")
        if type(document["schema_version"]) is not int or document["schema_version"] != 1:
            raise TaskValidationError("Unsupported task record schema")
        if not isinstance(document["status"], str) or document["status"] not in TASK_STATUSES:
            raise TaskValidationError("Stored task status is invalid")
        owner = document["_owner"]
        if not isinstance(owner, dict) or set(owner) != {
            "host", "pid", "process_identity", "instance_id"
        }:
            raise TaskValidationError("Stored task owner is invalid")
        if (
            not isinstance(owner["host"], str)
            or not owner["host"]
            or len(owner["host"]) > 255
            or type(owner["pid"]) is not int
            or owner["pid"] <= 0
            or (owner["process_identity"] is not None and not isinstance(owner["process_identity"], str))
            or not isinstance(owner["instance_id"], str)
            or not _TASK_ID.fullmatch(owner["instance_id"])
        ):
            raise TaskValidationError("Stored task owner is invalid")

        created_at = _validate_stored_timestamp(document["created_at"], "created_at")
        started_at = _validate_stored_timestamp(document["started_at"], "started_at", nullable=True)
        finished_at = _validate_stored_timestamp(document["finished_at"], "finished_at", nullable=True)
        progress = document["progress"]
        if not isinstance(progress, dict) or set(progress) != {"done", "total", "message"}:
            raise TaskValidationError("Stored task progress is invalid")
        done = progress["done"]
        total = progress["total"]
        if type(done) is not int or done < 0:
            raise TaskValidationError("Stored task progress is invalid")
        if total is not None and (type(total) is not int or total < done):
            raise TaskValidationError("Stored task progress is invalid")
        message = validate_message(progress["message"], label="stored progress message")
        if document["status"] == "running" and started_at is None:
            raise TaskValidationError("Stored task start timestamp is invalid")
        if document["status"] in {"succeeded", "failed", "interrupted"} and finished_at is None:
            raise TaskValidationError("Stored task finish timestamp is invalid")

        input_snapshot = validate_public_dict(document["input_snapshot"], label="stored input_snapshot")
        summary = None if document["summary"] is None else validate_public_dict(document["summary"], label="stored summary")
        result_ref = validate_reference(document["result_ref"], label="stored result_ref")
        legacy_ref = validate_reference(document["legacy_ref"], label="stored legacy_ref")
        error = _validate_stored_error(document["error"])
        return cls(
            schema_version=1,
            task_id=validate_task_id(document["task_id"]),
            kind=validate_kind(document["kind"]),
            status=document["status"],
            created_at=created_at,
            started_at=started_at,
            finished_at=finished_at,
            progress={"done": done, "total": total, "message": message},
            input_snapshot=input_snapshot,
            result_ref=result_ref,
            summary=summary,
            error=error,
            legacy_ref=legacy_ref,
            _owner=deepcopy(owner),
        )


def _validate_stored_timestamp(value: Any, label: str, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str):
        raise TaskValidationError(f"Stored task {label} is invalid")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise TaskValidationError(f"Stored task {label} is invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise TaskValidationError(f"Stored task {label} must be UTC")
    return value


def _validate_stored_error(value: Any) -> dict[str, str] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise TaskValidationError("Stored task error is invalid")
    if set(value) == {"type", "message"}:
        error_type = value["type"]
        if not isinstance(error_type, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]{0,127}", error_type):
            raise TaskValidationError("Stored task error is invalid")
        message = validate_message(value["message"], label="stored error message")
        if message != "Task failed":
            raise TaskValidationError("Stored task error is invalid")
        return {"type": error_type, "message": message}
    if set(value) == {"code", "message"}:
        return sanitize_error(value)
    raise TaskValidationError("Stored task error is invalid")
