from __future__ import annotations

import json
import math
import os
import re
import tempfile
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from app.core.config import Settings
from app.data.storage.parquet_store import MarketDataStore
from app.data.providers.tushare_provider import TushareProvider
from app.tasks.service import TaskService


_MAINTENANCE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
_DATE = re.compile(r"^\d{8}$")
_CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,15}$")

_DEFAULTS: dict[str, dict[str, Any]] = {
    "daily_update": {"date": None, "force": False, "skip_bars": False},
    "daily_basic_date": {},
    "stock_history": {
        "start": None, "end": None, "codes": [], "limit": 0, "workers": 8,
        "only_missing": False, "overwrite": False, "rate": 3.0,
    },
    "stock_daily_basic_history": {
        "start": None, "end": None, "codes": [], "limit": 0, "workers": 2,
        "only_missing": False, "rate": 3.0,
    },
    "full_market": {
        "skip_existing": True, "coverage_mode": "range", "continue_on_error": True,
        "sleep_seconds": 0.2,
    },
    "ensure_scope": {},
}
_REQUIRED: dict[str, set[str]] = {
    "daily_update": set(),
    "daily_basic_date": {"trade_date"},
    "stock_history": set(),
    "stock_daily_basic_history": set(),
    "full_market": {"dataset", "start_date", "end_date"},
    "ensure_scope": set(),
}
_KINDS = {
    "daily_update": "daily",
    "daily_basic_date": "daily",
    "stock_history": "full_history",
    "stock_daily_basic_history": "full_history",
    "full_market": "full_history",
    "ensure_scope": "ensure_scope",
}


class MaintenanceValidationError(ValueError):
    pass


class MaintenanceExecutionError(RuntimeError):
    def __init__(self, maintenance_id: str, task_id: str, safe_message: str) -> None:
        super().__init__(safe_message)
        self.maintenance_id = maintenance_id
        self.task_id = task_id


@dataclass(frozen=True)
class MaintenanceRequest:
    kind: str
    workflow: str
    options: dict[str, Any] = field(default_factory=dict)
    scope: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "workflow": self.workflow,
            "options": _json_safe(self.options),
            "scope": _json_safe(self.scope),
        }


@dataclass(frozen=True)
class MaintenanceTaskContext:
    service: TaskService
    task_id: str
    maintenance_id: str


@dataclass(frozen=True)
class MaintenanceResult:
    schema_version: int
    maintenance_id: str
    task_id: str
    workflow: str
    kind: str
    status: str
    started_at: str
    finished_at: str
    counts: dict[str, Any]
    stages: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    sync_ids: list[str] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    request: dict[str, Any] = field(default_factory=dict)
    legacy_payload: Any = field(default=None, repr=False, compare=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "maintenance_id": self.maintenance_id,
            "task_id": self.task_id,
            "workflow": self.workflow,
            "kind": self.kind,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "counts": _json_safe(self.counts),
            "stages": _json_safe(self.stages),
            "errors": _json_safe(self.errors),
            "warnings": _json_safe(self.warnings),
            "sync_ids": list(self.sync_ids),
            "outputs": list(self.outputs),
            "request": _json_safe(self.request),
        }

    def _storage_dict(self) -> dict[str, Any]:
        return {**self.to_dict(), "legacy_payload": _json_safe(self.legacy_payload)}


@dataclass(frozen=True)
class MaintenanceTaskHandle:
    context: MaintenanceTaskContext
    record: Any


class MaintenanceOverlapError(RuntimeError):
    pass


@dataclass(frozen=True)
class MaintenanceRootLease:
    root_key: str


_ROOT_GUARD_LOCK = threading.Lock()
_ACTIVE_DATA_ROOTS: set[str] = set()


def acquire_maintenance_root(store_or_root: MarketDataStore | str | os.PathLike[str]) -> MaintenanceRootLease:
    raw_root = getattr(store_or_root, "base_dir", store_or_root)
    root_key = str(Path(raw_root).expanduser().resolve())
    with _ROOT_GUARD_LOCK:
        if root_key in _ACTIVE_DATA_ROOTS:
            raise MaintenanceOverlapError("A data maintenance job is already active for this data root")
        _ACTIVE_DATA_ROOTS.add(root_key)
    return MaintenanceRootLease(root_key)


def release_maintenance_root(lease: MaintenanceRootLease) -> None:
    with _ROOT_GUARD_LOCK:
        _ACTIVE_DATA_ROOTS.discard(lease.root_key)


def validate_maintenance_request(request: MaintenanceRequest) -> MaintenanceRequest:
    if not isinstance(request, MaintenanceRequest):
        raise MaintenanceValidationError("request must be a MaintenanceRequest")
    workflow = request.workflow
    if workflow not in _DEFAULTS:
        raise MaintenanceValidationError("Unsupported maintenance workflow")
    if request.kind != _KINDS[workflow]:
        raise MaintenanceValidationError("kind does not match workflow")
    if not isinstance(request.options, dict):
        raise MaintenanceValidationError("options must be an object")
    unknown = set(request.options) - set(_DEFAULTS[workflow]) - _REQUIRED[workflow]
    if unknown:
        raise MaintenanceValidationError(f"Unknown option: {sorted(unknown)[0]}")
    missing = _REQUIRED[workflow] - set(request.options)
    if missing:
        raise MaintenanceValidationError(f"Missing option: {sorted(missing)[0]}")
    options = {**_DEFAULTS[workflow], **request.options}
    _validate_options(workflow, options)

    scope_dict: dict[str, Any] | None = None
    if workflow == "ensure_scope":
        if not isinstance(request.scope, dict):
            raise MaintenanceValidationError("ensure_scope requires a scope object")
        try:
            from app.market.scope import MarketScope

            scope = MarketScope.model_validate(request.scope)
        except Exception as exc:
            raise MaintenanceValidationError("scope is invalid") from exc
        scope_dict = scope.model_dump(mode="json")
    elif request.scope is not None:
        raise MaintenanceValidationError("scope is only valid for ensure_scope")

    return MaintenanceRequest(
        kind=request.kind,
        workflow=workflow,
        options=options,
        scope=scope_dict,
    )


def _validate_options(workflow: str, options: dict[str, Any]) -> None:
    if workflow == "daily_update":
        _validate_optional_date(options["date"], "date")
        _validate_bool(options["force"], "force")
        _validate_bool(options["skip_bars"], "skip_bars")
        return
    if workflow == "daily_basic_date":
        _validate_date(options["trade_date"], "trade_date")
        return
    if workflow in {"stock_history", "stock_daily_basic_history"}:
        _validate_optional_date(options["start"], "start")
        _validate_optional_date(options["end"], "end")
        codes = options["codes"]
        if not isinstance(codes, list) or any(not isinstance(code, str) or not _CODE.fullmatch(code) for code in codes):
            raise MaintenanceValidationError("codes must be a list of valid security codes")
        if type(options["limit"]) is not int:
            raise MaintenanceValidationError("limit must be an integer")
        if type(options["workers"]) is not int or options["workers"] < 1:
            raise MaintenanceValidationError("workers must be a positive integer")
        if type(options["only_missing"]) is not bool:
            raise MaintenanceValidationError("only_missing must be a boolean")
        if workflow == "stock_history" and type(options["overwrite"]) is not bool:
            raise MaintenanceValidationError("overwrite must be a boolean")
        rate = options["rate"]
        if type(rate) not in {int, float} or not math.isfinite(float(rate)) or rate < 0:
            raise MaintenanceValidationError("rate must be a nonnegative number")
        return
    if workflow == "full_market":
        if options["dataset"] not in {"daily", "daily_basic"}:
            raise MaintenanceValidationError("dataset must be daily or daily_basic")
        _validate_date(options["start_date"], "start_date")
        _validate_date(options["end_date"], "end_date")
        if options["start_date"] > options["end_date"]:
            raise MaintenanceValidationError("start_date must be <= end_date")
        if type(options["skip_existing"]) is not bool or type(options["continue_on_error"]) is not bool:
            raise MaintenanceValidationError("skip_existing and continue_on_error must be booleans")
        if options["coverage_mode"] not in {"range", "date", "strict_count", "strict_exact"}:
            raise MaintenanceValidationError("coverage_mode is invalid")
        seconds = options["sleep_seconds"]
        if type(seconds) not in {int, float} or not math.isfinite(float(seconds)) or seconds < 0:
            raise MaintenanceValidationError("sleep_seconds must be a nonnegative number")


def _validate_bool(value: Any, name: str) -> None:
    if type(value) is not bool:
        raise MaintenanceValidationError(f"{name} must be a boolean")

def _validate_optional_date(value: Any, name: str) -> None:
    if value is not None:
        _validate_date(value, name)


def _validate_date(value: Any, name: str) -> None:
    if not isinstance(value, str) or not _DATE.fullmatch(value):
        raise MaintenanceValidationError(f"{name} must use YYYYMMDD")


def create_maintenance_task(
    settings: Settings,
    request: MaintenanceRequest,
    *,
    service: TaskService | None = None,
    maintenance_id: str | None = None,
) -> MaintenanceTaskHandle:
    normalized = validate_maintenance_request(request)
    maintenance_id = _validate_maintenance_id(maintenance_id or uuid4().hex)
    task_service = service or TaskService(_resolved_project_path(settings, settings.paths.result_dir))
    record = task_service.create(
        "data_update",
        {"request": normalized.to_dict()},
        legacy_ref={"kind": "data_update", "id": maintenance_id},
    )
    context = MaintenanceTaskContext(task_service, record.task_id, maintenance_id)
    try:
        write_maintenance_operation(settings, maintenance_id, record.task_id, "queued")
    except Exception:
        try:
            task_service.fail(record.task_id, RuntimeError("Maintenance operation could not be indexed"))
        except Exception:
            raise MaintenanceExecutionError(
                maintenance_id, record.task_id, "maintenance task could not be initialized"
            ) from None
        raise MaintenanceExecutionError(
            maintenance_id, record.task_id, "maintenance operation could not be initialized"
        ) from None
    return MaintenanceTaskHandle(context=context, record=record)


def write_maintenance_operation(
    settings: Settings,
    maintenance_id: str,
    task_id: str,
    status: str,
) -> None:
    maintenance_id = _validate_maintenance_id(maintenance_id)
    payload = {
        "maintenance_id": maintenance_id,
        "task_id": task_id,
        "status": status,
        "updated_at": _now(),
    }
    _atomic_json(_operation_path(settings, maintenance_id), payload)


def read_maintenance_operation(settings: Settings, maintenance_id: str) -> dict[str, str] | None:
    maintenance_id = _validate_maintenance_id(maintenance_id)
    path = _operation_path(settings, maintenance_id)
    if not path.exists():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("maintenance_id") != maintenance_id:
        raise ValueError("Maintenance operation record is invalid")
    return {
        "maintenance_id": maintenance_id,
        "task_id": str(payload.get("task_id", "")),
        "status": str(payload.get("status", "queued")),
    }


def run_maintenance(
    settings: Settings,
    request: MaintenanceRequest,
    *,
    task: MaintenanceTaskContext | None = None,
    provider: object | None = None,
    store: MarketDataStore | None = None,
) -> MaintenanceResult:
    normalized = validate_maintenance_request(request)
    maintenance_id = _validate_maintenance_id(task.maintenance_id if task else uuid4().hex)
    if task is None:
        handle = create_maintenance_task(
            settings,
            normalized,
            service=TaskService(_resolved_project_path(settings, settings.paths.result_dir)),
            maintenance_id=maintenance_id,
        )
        task = handle.context

    task_service = task.service
    task_id = task.task_id
    started_at = _now()
    progress_state = {"done": 0}

    def progress(done: int, total: int | None, message: str) -> None:
        safe_done = max(progress_state["done"], int(done))
        safe_total = total
        if safe_total is not None and safe_total < safe_done:
            safe_total = None
        task_service.progress(task_id, safe_done, safe_total, _safe_progress_message(message))
        progress_state["done"] = safe_done

    counts = _empty_counts(normalized.workflow)
    stages: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    warnings: list[str] = []
    sync_ids: list[str] = []
    outputs: list[str] = []
    legacy_payload: Any = None
    outcome_loaded = False

    try:
        record = task_service.get(task_id)
        if record.status == "queued":
            task_service.start(task_id)
        elif record.status != "running":
            raise MaintenanceValidationError("maintenance task is not queued or running")
        write_maintenance_operation(settings, maintenance_id, task_id, "running")

        active_store = store or MarketDataStore(_resolved_project_path(settings, settings.paths.data_dir))
        active_provider = provider if provider is not None else TushareProvider(settings.tushare.token)

        from app.data.maintenance_adapters import execute_maintenance

        outcome = execute_maintenance(
            settings=settings,
            request=normalized,
            provider=active_provider,
            store=active_store,
            progress=progress,
        )
        counts = outcome.counts
        stages = outcome.stages
        errors = outcome.errors
        warnings = outcome.warnings
        sync_ids = outcome.sync_ids
        outputs = outcome.outputs
        legacy_payload = outcome.legacy_payload
        outcome_loaded = True

        final_done = max(progress_state["done"], int(counts.get("completed", 0)))
        total = counts.get("requested")
        if type(total) is not int or total < final_done:
            total = None
        progress(final_done, total, "maintenance finished")
    except Exception as exc:
        if not outcome_loaded:
            counts = {
                **counts,
                "failed": max(1, int(counts.get("failed", 0))),
                "completed": max(1, int(counts.get("completed", 0)), progress_state["done"]),
            }
        errors = [*errors, _safe_error(normalized.workflow, exc)]
        legacy_payload = _mark_legacy_execution_fatal(normalized.workflow, legacy_payload)
        warnings = [*warnings, "maintenance execution failed"]

    result = MaintenanceResult(
        schema_version=1,
        maintenance_id=maintenance_id,
        task_id=task_id,
        workflow=normalized.workflow,
        kind=normalized.kind,
        status=_status(counts, errors, stages),
        started_at=started_at,
        finished_at=_now(),
        counts=counts,
        stages=stages,
        errors=errors,
        warnings=warnings,
        sync_ids=sync_ids,
        outputs=outputs,
        request=normalized.to_dict(),
        legacy_payload=legacy_payload,
    )
    result = _persist_maintenance_result_or_fail(settings, result, task_service, task_id)

    try:
        write_maintenance_operation(settings, maintenance_id, task_id, result.status)
    except Exception as exc:
        result = _mark_maintenance_failed(result, exc, "maintenance operation index could not be finalized")
        result = _persist_maintenance_result_or_fail(settings, result, task_service, task_id)
        try:
            write_maintenance_operation(settings, maintenance_id, task_id, "failed")
        except Exception:
            _fail_task_or_raise(task_service, task_id, maintenance_id)
            raise MaintenanceExecutionError(
                maintenance_id, task_id, "maintenance operation index could not be finalized"
            ) from None
        _fail_task_or_raise(task_service, task_id, maintenance_id)
        return result

    if result.status == "success":
        try:
            task_service.succeed(
                task_id,
                result_ref={"kind": "data_update", "id": maintenance_id},
                summary={
                    "workflow": result.workflow,
                    "status": result.status,
                    "completed": result.counts["completed"],
                    "success": result.counts["success"],
                    "failed": result.counts["failed"],
                    "rows": result.counts["rows"],
                },
            )
        except Exception as exc:
            result = _mark_maintenance_failed(result, exc, "maintenance task could not be marked successful")
            result = _persist_maintenance_result_or_fail(settings, result, task_service, task_id)
            try:
                write_maintenance_operation(settings, maintenance_id, task_id, "failed")
            except Exception:
                _fail_task_or_raise(task_service, task_id, maintenance_id)
                raise MaintenanceExecutionError(
                    maintenance_id, task_id, "maintenance operation index could not be finalized"
                ) from None
            _fail_task_or_raise(task_service, task_id, maintenance_id)
            return result
    else:
        _fail_task_or_raise(task_service, task_id, maintenance_id)

    return result


def _mark_maintenance_failed(
    result: MaintenanceResult,
    exc: BaseException,
    warning: str,
) -> MaintenanceResult:
    counts = dict(result.counts)
    return MaintenanceResult(
        schema_version=result.schema_version,
        maintenance_id=result.maintenance_id,
        task_id=result.task_id,
        workflow=result.workflow,
        kind=result.kind,
        status="failed",
        started_at=result.started_at,
        finished_at=_now(),
        counts=counts,
        stages=result.stages,
        errors=[*result.errors, _safe_error(result.workflow, exc)],
        warnings=[*result.warnings, warning],
        sync_ids=result.sync_ids,
        outputs=result.outputs,
        request=result.request,
        legacy_payload=_mark_legacy_execution_fatal(result.workflow, result.legacy_payload),
    )


def _mark_legacy_execution_fatal(workflow: str, payload: Any) -> Any:
    if workflow not in {"stock_history", "stock_daily_basic_history"}:
        return payload
    marker = {"fatal": _legacy_error_message(workflow)}
    return {**payload, **marker} if isinstance(payload, dict) else marker


def _persist_maintenance_result_or_fail(
    settings: Settings,
    result: MaintenanceResult,
    task_service: TaskService,
    task_id: str,
) -> MaintenanceResult:
    try:
        _atomic_json(_result_path(settings, result.maintenance_id), result._storage_dict())
        return result
    except Exception as exc:
        failed = _mark_maintenance_failed(result, exc, "maintenance result could not be persisted")
        try:
            _atomic_json(_result_path(settings, failed.maintenance_id), failed._storage_dict())
        except Exception:
            _fail_task_or_raise(task_service, task_id, failed.maintenance_id)
            raise MaintenanceExecutionError(
                failed.maintenance_id, task_id, "maintenance result could not be persisted"
            ) from None
        return failed


def _fail_task_or_raise(task_service: TaskService, task_id: str, maintenance_id: str) -> None:
    try:
        task_service.fail(task_id, RuntimeError("Maintenance operation failed"))
    except Exception:
        raise MaintenanceExecutionError(
            maintenance_id, task_id, "maintenance task could not be terminalized"
        ) from None

def load_maintenance_result(settings: Settings, maintenance_id: str) -> MaintenanceResult | None:
    maintenance_id = _validate_maintenance_id(maintenance_id)
    path = _result_path(settings, maintenance_id)
    if not path.exists():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    return MaintenanceResult(
        schema_version=int(payload["schema_version"]),
        maintenance_id=str(payload["maintenance_id"]),
        task_id=str(payload["task_id"]),
        workflow=str(payload["workflow"]),
        kind=str(payload["kind"]),
        status=str(payload["status"]),
        started_at=str(payload["started_at"]),
        finished_at=str(payload["finished_at"]),
        counts=dict(payload["counts"]),
        stages=list(payload.get("stages", [])),
        errors=list(payload.get("errors", [])),
        warnings=list(payload.get("warnings", [])),
        sync_ids=list(payload.get("sync_ids", [])),
        outputs=list(payload.get("outputs", [])),
        request=dict(payload.get("request", {})),
        legacy_payload=payload.get("legacy_payload"),
    )


def _empty_counts(workflow: str) -> dict[str, Any]:
    unit = "trade_date" if workflow in {"daily_update", "daily_basic_date", "full_market"} else "asset"
    return {
        "unit": unit,
        "requested": None,
        "completed": 0,
        "success": 0,
        "skipped": 0,
        "empty": 0,
        "failed": 0,
        "rows": 0,
    }


def _status(
    counts: dict[str, Any],
    errors: list[dict[str, str]] | None = None,
    stages: list[dict[str, Any]] | None = None,
) -> str:
    failed = int(counts.get("failed") or 0)
    completed = int(counts.get("completed") or 0)
    success = int(counts.get("success") or 0)
    if not failed and not errors:
        return "success"
    stage_success = any(int(stage.get("success") or 0) > 0 for stage in (stages or []))
    if success or stage_success or completed > failed:
        return "partial"
    return "failed"


def _safe_error(item: str, exc: BaseException) -> dict[str, str]:
    return {
        "item": item if _safe_item(item) else "maintenance",
        "code": _safe_code(type(exc).__name__),
        "message": "maintenance operation failed",
    }


def _safe_item(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}", value))


def _safe_code(value: str) -> str:
    result = re.sub(r"[^A-Za-z0-9_.-]", "_", value)[:64]
    return result or "execution_error"


def _safe_progress_message(value: str) -> str:
    return value if value in {
        "daily update", "stock history", "daily basic history", "full market sync",
        "ensure scope", "maintenance finished", "maintenance failed",
    } else "data maintenance"


def _legacy_error_message(workflow: str) -> str:
    return "maintenance operation failed"


def _validate_maintenance_id(value: str) -> str:
    if not isinstance(value, str) or not _MAINTENANCE_ID.fullmatch(value):
        raise MaintenanceValidationError("Invalid maintenance identifier")
    return value


def _resolved_project_path(settings: Settings, value: str | os.PathLike[str]) -> Path:
    candidate = Path(value).expanduser()
    if candidate.is_absolute():
        return candidate
    return Path(settings.project_root).expanduser() / candidate


def _result_dir(settings: Settings) -> Path:
    return _resolved_project_path(settings, settings.paths.result_dir) / "data_updates"


def _result_path(settings: Settings, maintenance_id: str) -> Path:
    return _result_dir(settings) / f"{_validate_maintenance_id(maintenance_id)}.json"


def _operation_path(settings: Settings, maintenance_id: str) -> Path:
    return _result_dir(settings) / "operations" / f"{_validate_maintenance_id(maintenance_id)}.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    text = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        descriptor, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        temporary = Path(name)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except Exception:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Path):
        return value.as_posix()
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if hasattr(value, "model_dump"):
        return _json_safe(value.model_dump(mode="json"))
    if hasattr(value, "to_dict") and callable(value.to_dict):
        return _json_safe(value.to_dict())
    if hasattr(value, "__dataclass_fields__"):
        from dataclasses import asdict

        return _json_safe(asdict(value))
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if hasattr(value, "item") and callable(value.item):
        return _json_safe(value.item())
    return str(value)
