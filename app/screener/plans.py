"""Persistent, immutable revisions of user-authored screening plans."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.config import PROJECT_ROOT
from app.screener.requests import validate_screen_request


_PLAN_ID = re.compile(r"^sp_[0-9a-f]{32}$")
_REVISION = re.compile(r"^[0-9a-f]{64}$")
_MODE = {"expression", "factor"}
_STORE_LOCKS: dict[str, threading.RLock] = {}
_STORE_LOCKS_GUARD = threading.Lock()


def _store_lock(root: Path) -> threading.RLock:
    key = os.path.normcase(str(root.resolve()))
    with _STORE_LOCKS_GUARD:
        lock = _STORE_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _STORE_LOCKS[key] = lock
        return lock


class ScreenPlanError(ValueError):
    """Base class for safe screening-plan errors."""


class ScreenPlanNotFoundError(ScreenPlanError):
    pass


class ScreenPlanValidationError(ScreenPlanError):
    pass


@dataclass(frozen=True)
class ScreenPlan:
    schema_version: int
    plan_id: str
    revision: str
    name: str
    mode: str
    request: dict[str, Any]
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "plan_id": self.plan_id,
            "revision": self.revision,
            "name": self.name,
            "mode": self.mode,
            "request": json.loads(json.dumps(self.request, allow_nan=False, ensure_ascii=False)),
            "created_at": self.created_at,
        }


class ScreenPlanStore:
    def __init__(self, result_dir: str | os.PathLike[str]) -> None:
        root = Path(result_dir).expanduser()
        if not root.is_absolute():
            root = Path(PROJECT_ROOT) / root
        self.root = root.absolute() / "screen_plans"
        self._lock = _store_lock(self.root)

    def save(
        self,
        *,
        name: str,
        mode: str,
        request: dict[str, Any],
        plan_id: str | None = None,
    ) -> ScreenPlan:
        safe_name = _validate_name(name)
        if not isinstance(mode, str) or mode not in _MODE:
            raise ScreenPlanValidationError("mode must be expression or factor")
        if plan_id is not None:
            _validate_plan_id(plan_id)
        try:
            parsed = validate_screen_request(mode, request)
            clean_request = parsed.model_dump(mode="json")
            canonical = _canonical_json({"mode": mode, "request": clean_request})
        except ScreenPlanValidationError:
            raise
        except (TypeError, ValueError) as exc:
            raise ScreenPlanValidationError(str(exc) or "invalid screen request") from exc

        revision = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        with self._lock:
            active_id = plan_id or f"sp_{uuid.uuid4().hex}"
            plan_dir = self.root / active_id
            latest_path = plan_dir / "latest.json"
            if plan_id is not None and not latest_path.is_file():
                raise ScreenPlanNotFoundError("screen plan not found")
            if latest_path.exists():
                current = _read_json(latest_path, ScreenPlanValidationError)
                if current.get("plan_id") != active_id:
                    raise ScreenPlanValidationError("stored plan pointer is invalid")
                current_mode = current.get("mode")
                if current_mode is not None and current_mode != mode:
                    raise ScreenPlanValidationError("a plan cannot change mode")
                latest_name = current.get("name")
            else:
                latest_name = None

            revision_path = plan_dir / "revisions" / f"{revision}.json"
            revision_exists = revision_path.exists()
            if revision_exists:
                existing = _read_json(revision_path, ScreenPlanValidationError)
                if existing.get("plan_id") != active_id or existing.get("revision") != revision:
                    raise ScreenPlanValidationError("stored plan revision is invalid")
                created_at = existing.get("created_at")
            else:
                created_at = _now()
                document = {
                    "schema_version": 1,
                    "plan_id": active_id,
                    "revision": revision,
                    "name": safe_name,
                    "mode": mode,
                    "request": clean_request,
                    "created_at": created_at,
                }
                _atomic_write(revision_path, _json_text(document))

            pointer = {
                "schema_version": 1,
                "plan_id": active_id,
                "revision": revision,
                "name": safe_name,
                "mode": mode,
                "updated_at": _now(),
            }
            try:
                _atomic_write(latest_path, _json_text(pointer))
            except OSError as exc:
                if not revision_exists and not _latest_points_to(plan_dir, active_id, revision):
                    _remove_revision(revision_path)
                    if plan_id is None:
                        _remove_empty_plan(plan_dir)
                raise ScreenPlanValidationError("could not update latest plan revision") from exc

            return ScreenPlan(
                schema_version=1,
                plan_id=active_id,
                revision=revision,
                name=safe_name,
                mode=mode,
                request=clean_request,
                created_at=str(created_at),
            )

    def get(self, plan_id: str, revision: str | None = None) -> ScreenPlan:
        _validate_plan_id(plan_id)
        if revision is not None and not _REVISION.fullmatch(revision):
            raise ScreenPlanNotFoundError("screen plan not found")
        plan_dir = self.root / plan_id
        if revision is None:
            latest_path = plan_dir / "latest.json"
            if not latest_path.is_file():
                raise ScreenPlanNotFoundError("screen plan not found")
            latest = _read_json(latest_path, ScreenPlanValidationError)
            revision = latest.get("revision")
            name = latest.get("name")
            if not isinstance(revision, str) or not _REVISION.fullmatch(revision):
                raise ScreenPlanValidationError("stored plan pointer is invalid")
        else:
            name = None
        revision_path = plan_dir / "revisions" / f"{revision}.json"
        if not revision_path.is_file():
            raise ScreenPlanNotFoundError("screen plan revision not found")
        document = _read_json(revision_path, ScreenPlanValidationError)
        plan = _document_to_plan(document, expected_id=plan_id, expected_revision=revision)
        if name is not None:
            plan = ScreenPlan(**{**plan.__dict__, "name": _validate_name(name)})
        return plan

    def list(self) -> list[ScreenPlan]:
        if not self.root.exists():
            return []
        plans: list[ScreenPlan] = []
        for entry in sorted(self.root.iterdir(), key=lambda item: item.name):
            if not entry.is_dir() or not _PLAN_ID.fullmatch(entry.name):
                continue
            try:
                plans.append(self.get(entry.name))
            except ScreenPlanNotFoundError:
                continue
        return plans

    def list_versions(self, plan_id: str) -> list[ScreenPlan]:
        _validate_plan_id(plan_id)
        revisions_dir = self.root / plan_id / "revisions"
        if not revisions_dir.is_dir():
            raise ScreenPlanNotFoundError("screen plan not found")
        plans = [
            _document_to_plan(_read_json(path, ScreenPlanValidationError), expected_id=plan_id, expected_revision=path.stem)
            for path in revisions_dir.glob("*.json")
            if _REVISION.fullmatch(path.stem)
        ]
        return sorted(plans, key=lambda item: (item.created_at, item.revision), reverse=True)


def _validate_name(name: Any) -> str:
    if not isinstance(name, str):
        raise ScreenPlanValidationError("name must be a string")
    cleaned = name.strip()
    if not cleaned or len(cleaned) > 80 or any(ord(char) < 32 for char in cleaned):
        raise ScreenPlanValidationError("name must contain 1 to 80 printable characters")
    return cleaned


def _validate_plan_id(plan_id: str) -> None:
    if not isinstance(plan_id, str) or not _PLAN_ID.fullmatch(plan_id):
        raise ScreenPlanNotFoundError("screen plan not found")


def _document_to_plan(document: Any, *, expected_id: str, expected_revision: str) -> ScreenPlan:
    if not isinstance(document, dict):
        raise ScreenPlanValidationError("stored plan is invalid")
    try:
        if document.get("schema_version") != 1 or document.get("plan_id") != expected_id:
            raise ScreenPlanValidationError("stored plan is invalid")
        revision = document.get("revision")
        mode = document.get("mode")
        if revision != expected_revision or mode not in _MODE:
            raise ScreenPlanValidationError("stored plan is invalid")
        if mode == "factor":
            # Keep retired factor plans inspectable without invoking the retired
            # request model or any factor executor.
            request = document.get("request")
            if not isinstance(request, dict):
                raise ScreenPlanValidationError("stored plan request is invalid")
            request = json.loads(json.dumps(request, ensure_ascii=False, allow_nan=False))
        else:
            request_model = validate_screen_request(mode, document.get("request"))
            request = request_model.model_dump(mode="json")
        actual_revision = hashlib.sha256(_canonical_json({"mode": mode, "request": request}).encode("utf-8")).hexdigest()
        if actual_revision != revision:
            raise ScreenPlanValidationError("stored plan revision does not match its content")
        created_at = document.get("created_at")
        if not isinstance(created_at, str):
            raise ScreenPlanValidationError("stored plan timestamp is invalid")
        datetime.fromisoformat(created_at)
        return ScreenPlan(
            schema_version=1,
            plan_id=expected_id,
            revision=revision,
            name=_validate_name(document.get("name")),
            mode=mode,
            request=request,
            created_at=created_at,
        )
    except ScreenPlanValidationError:
        raise
    except (TypeError, ValueError, KeyError) as exc:
        raise ScreenPlanValidationError("stored plan is invalid") from exc


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"


def _read_json(path: Path, error_type: type[ScreenPlanError]) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise error_type("stored screen plan is invalid") from exc


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False) as handle:
            temporary = handle.name
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass


def _remove_revision(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass
    try:
        path.parent.rmdir()
    except OSError:
        pass


def _latest_points_to(plan_dir: Path, plan_id: str, revision: str) -> bool:
    latest_path = plan_dir / "latest.json"
    if not latest_path.is_file():
        return False
    try:
        pointer = _read_json(latest_path, ScreenPlanValidationError)
    except ScreenPlanError:
        # Corrupt/unreadable pointer state is ambiguous; preserve the revision.
        return True
    return isinstance(pointer, dict) and pointer.get("plan_id") == plan_id and pointer.get("revision") == revision


def _remove_empty_plan(path: Path) -> None:
    try:
        path.rmdir()
    except OSError:
        pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")
