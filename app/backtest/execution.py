from __future__ import annotations

import copy
import hashlib
import json
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass, field
from typing import Any, Callable

from app.backtest import adapters
from app.backtest.adapters import AdapterContext
from app.backtest.commands import BacktestCancelled, ExecutionError, RunCommand, RunOutcome
from app.backtest.run_settings import ExpectedSourceChanged, ResolvedRunSettings, prepare_run_settings
from app.strategy_runtime import loader
from app.strategy_runtime.loader import StrategyNotFoundError, StrategyRetiredError
from app.backtest.runs import BacktestRunRecord, BacktestRunStatus, BacktestRunStore, validate_backtest_id
from app.core.config import Settings
from app.tasks.models import (
    TaskNotFoundError, TaskValidationError, is_sensitive_key, validate_public_dict, validate_public_scalar,
)
from app.tasks.service import TaskService


_ENTRY_ADAPTERS = {
    "unified": "run_unified",
    "legacy_strategy": "run_legacy_strategy",
    "legacy_cli": "run_legacy_cli",
}
_RETIRED_ENTRIES = {"portfolio", "portfolio_rule"}
_OMIT = object()
_CANCELLED_TASK_ERROR = {"code": "user_cancelled", "message": "用户已停止回测"}


@dataclass(frozen=True)
class _MappedExecutionFailure(Exception):
    status_code: int
    detail: str
    cause: BaseException
    body_extra: dict[str, Any] | None = None
    include_backtest_id: bool = True


@dataclass
class _ExecutionControl:
    cancel_event: threading.Event = field(default_factory=threading.Event)
    lock: Any = field(default_factory=threading.RLock)
    future: Any | None = None


class _TaskProgressReporter:
    _PHASES = ("排队", "准备", "计算", "整理", "保存", "完成")

    def __init__(
        self,
        tasks: TaskService,
        task_id: str | Callable[[], str | None],
        control: _ExecutionControl | None = None,
    ) -> None:
        self.tasks = tasks
        self._task_id = task_id
        self._control = control
        self._last_at: float | None = None
        self._last_stage: str | None = None
        self._done = 0
        self._total: int | None = None
        self._lock = threading.Lock()

    def __call__(self, done: int, total: int | None, message: str) -> None:
        if self._control is None:
            self._emit(done, total, message)
            return
        with self._control.lock:
            if self._control.cancel_event.is_set():
                raise BacktestCancelled("用户已停止回测")
            self._emit(done, total, message)

    def _emit(self, done: int, total: int | None, message: str) -> None:
        stage = self._stage(message, total)
        now = time.monotonic()
        with self._lock:
            previous_done = self._done
            previous_total = self._total
            self._done = done
            self._total = total
            task_id = self._task_id() if callable(self._task_id) else self._task_id
            if task_id is None:
                return
            first = self._last_at is None
            changed_phase = stage != self._last_stage
            final = stage == "完成" or (
                total is not None
                and done == total
                and (previous_done != done or previous_total != total)
            )
            if not (first or changed_phase or final or now - self._last_at >= 1.0):
                return
            self.tasks.progress(task_id, done, total, message)
            self._last_at = now
            self._last_stage = stage

    def report_stage(self, stage: str, detail: str) -> None:
        self(self._done, self._total, f"{stage}：{detail}")

    @classmethod
    def _stage(cls, message: str, total: int | None) -> str:
        for phase in cls._PHASES:
            if message == phase or message.startswith((phase + "：", phase + ":", phase + " ")):
                if phase == "准备":
                    detail = message.split("：", 1)[1] if "：" in message else message.split(":", 1)[1]
                    subphase = detail.strip().split(maxsplit=1)[0] if detail.strip() else ""
                    return f"准备:{subphase}"
                if phase == "计算":
                    return phase
                return phase
        return "准备" if total is None else "计算"


class BacktestExecutionService:
    """Shared task/run lifecycle around the four existing backtest adapters."""

    def __init__(
        self,
        settings: Settings,
        tasks: TaskService,
        *,
        configuration_resolver: Any | None = None,
    ) -> None:
        self.settings = settings
        self.tasks = tasks
        self.configuration_resolver = configuration_resolver
        self._submission_lock = threading.RLock()
        self._submissions: dict[str, str] = {}
        self._jobs: dict[str, _ExecutionControl] = {}
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="qbw-backtest")
        self._closed = False

    def shutdown(self, *, wait: bool = False) -> None:
        with self._submission_lock:
            if self._closed:
                return
            self._closed = True
        self._executor.shutdown(wait=wait, cancel_futures=True)
        with self._submission_lock:
            self._jobs.clear()

    def submit(
        self,
        command: RunCommand | Callable[[], RunCommand],
        *,
        submission_id: Any | None = None,
        request_fingerprint: str | None = None,
        submission_summary: dict[str, Any] | None = None,
    ) -> Any:
        lazy_command = callable(command) and not isinstance(command, RunCommand)
        if lazy_command and request_fingerprint is None:
            raise ExecutionError(400, {"detail": "A request fingerprint is required for deferred preparation"})
        try:
            canonical_id = uuid.uuid4() if submission_id is None else uuid.UUID(str(submission_id))
        except (TypeError, ValueError, AttributeError):
            raise ExecutionError(400, {"detail": "Invalid submission identifier"}) from None
        task_id = canonical_id.hex
        if request_fingerprint is not None:
            if not isinstance(request_fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", request_fingerprint):
                raise ExecutionError(400, {"detail": "Invalid request fingerprint"})
            fingerprint = request_fingerprint
        elif isinstance(command, RunCommand):
            fingerprint = _command_fingerprint(command)
        else:
            raise ExecutionError(400, {"detail": "Invalid backtest command"})

        with self._submission_lock:
            if self._closed:
                raise ExecutionError(503, {"detail": "Backtest executor is shutting down"})
            previous = self._submissions.get(task_id)
            if previous is not None:
                if previous != fingerprint:
                    raise ExecutionError(409, {"detail": "Submission identifier was already used for a different request"})
                return self.tasks.get(task_id)
            try:
                existing = self.tasks.get(task_id)
            except TaskNotFoundError:
                existing = None
            if existing is not None:
                if existing.input_snapshot.get("submission_fingerprint") != fingerprint:
                    raise ExecutionError(409, {"detail": "Submission identifier was already used for a different request"})
                self._submissions[task_id] = fingerprint
                return existing

            prepared = command() if lazy_command else command
            self._validate_submitted_command(prepared)
            try:
                frozen = self._freeze_command(prepared)
                request_snapshot = _prepared_submission_snapshot(frozen, self.settings)
            except ExpectedSourceChanged as exc:
                raise ExecutionError(
                    409,
                    {"detail": "The strategy source changed after preview", "code": "strategy_source_changed"},
                ) from exc
            except Exception as exc:
                detail = _safe_detail(str(exc)) or "Backtest execution failed"
                task = self.tasks.create(
                    "backtest",
                    _make_submission_task_snapshot(
                        prepared,
                        fingerprint,
                        submission_summary=submission_summary,
                    ),
                    persist=True,
                    task_id=task_id,
                    progress_message="排队：等待回测执行",
                )
                self._submissions[task_id] = fingerprint
                self.tasks.fail(task_id, _task_error(detail))
                raise ExecutionError(
                    _exception_status(exc),
                    {"detail": detail, "task_id": task_id},
                    task_id=task_id,
                ) from exc
            try:
                task = self.tasks.create(
                    "backtest",
                    _make_submission_task_snapshot(
                        frozen,
                        fingerprint,
                        submission_summary=submission_summary,
                        request_snapshot=request_snapshot,
                    ),
                    persist=True,
                    task_id=task_id,
                    progress_message="排队：等待回测执行",
                )
            except Exception as exc:
                raise ExecutionError(500, {"detail": "Could not persist the frozen backtest request"}) from exc
            self._submissions[task_id] = fingerprint
            control = _ExecutionControl()
            self._jobs[task_id] = control
            try:
                control.future = self._executor.submit(self._run_submitted, frozen, task_id, control)
            except RuntimeError as exc:
                self._jobs.pop(task_id, None)
                detail = "Backtest executor is shutting down"
                self.tasks.fail(task_id, _task_error(detail))
                raise ExecutionError(503, {"detail": detail, "task_id": task_id}, task_id=task_id) from exc
            return task

    @staticmethod
    def _validate_submitted_command(command: Any) -> None:
        if not isinstance(command, RunCommand):
            raise ExecutionError(400, {"detail": "Invalid backtest command"})
        if command.entry in _RETIRED_ENTRIES:
            raise ExecutionError(410, {"detail": "Legacy portfolio execution is retired"})
        if command.entry not in _ENTRY_ADAPTERS:
            raise ExecutionError(400, {"detail": "Invalid backtest entry"})
        if type(command.persist) is not bool or not command.persist or not isinstance(command.payload, dict):
            raise ExecutionError(422, {"detail": "Background backtests require persist=true"})
        if command.entry == "unified" and "persist" in command.payload:
            if command.payload["persist"] is not command.persist:
                raise ExecutionError(400, {"detail": "Conflicting persist values"})

    def _freeze_command(self, command: RunCommand) -> RunCommand:
        frozen = copy.deepcopy(command)
        payload = copy.deepcopy(frozen.payload)
        prepared_settings: ResolvedRunSettings | None = None
        if frozen.entry == "unified":
            prepared_settings = prepare_run_settings(payload, self.settings)
            payload = prepared_settings.frozen_payload(payload)
        return RunCommand(
            entry=frozen.entry,
            payload=payload,
            persist=frozen.persist,
            configuration_id=frozen.configuration_id,
            revision=frozen.revision,
            allow_source_drift=frozen.allow_source_drift,
            replay_context=copy.deepcopy(frozen.replay_context),
            source_guard=copy.deepcopy(frozen.source_guard),
            replay_validation=copy.deepcopy(frozen.replay_validation),
            prepared_settings=prepared_settings,
        )

    def _run_submitted(self, command: RunCommand, task_id: str, control: _ExecutionControl) -> None:
        try:
            with control.lock:
                if control.cancel_event.is_set():
                    record = self.tasks.get(task_id)
                    if record.status == "queued":
                        self.tasks.interrupt(task_id, _CANCELLED_TASK_ERROR)
                    return
                record = self.tasks.get(task_id)
                if record.status != "queued":
                    return
                self.tasks.start(task_id)
            self.run(command, task_id=task_id, control=control, task_started=True)
        except BacktestCancelled:
            return
        except ExecutionError as exc:
            try:
                record = self.tasks.get(task_id)
                if record.status in {"queued", "running"}:
                    detail = exc.response_body.get("detail")
                    self.tasks.fail(
                        task_id,
                        _task_error(detail if isinstance(detail, str) else "Backtest execution failed"),
                    )
            except Exception:
                pass
            return
        except Exception as exc:
            try:
                self.tasks.fail(task_id, _task_error(str(exc)))
            except Exception:
                return
        finally:
            with self._submission_lock:
                self._jobs.pop(task_id, None)

    def cancel(self, task_id: str) -> dict[str, Any]:
        try:
            record = self.tasks.get(task_id)
        except TaskNotFoundError:
            raise ExecutionError(404, {"code": "task_not_found", "message": "Task not found"}) from None
        except TaskValidationError:
            raise ExecutionError(422, {"code": "invalid_task_id", "message": "Invalid task identifier"}) from None
        if record.kind != "backtest":
            raise ExecutionError(409, {"code": "unsupported_task_kind", "message": "Only backtest tasks can be cancelled"})
        if record.status in {"succeeded", "failed", "interrupted"}:
            return {"task_id": task_id, "status": record.status}
        with self._submission_lock:
            control = self._jobs.get(task_id)
        if control is None:
            raise ExecutionError(409, {"code": "cancellation_unavailable", "message": "Cancellation control is unavailable for this task"})
        with control.lock:
            record = self.tasks.get(task_id)
            if record.status in {"succeeded", "failed", "interrupted"}:
                return {"task_id": task_id, "status": record.status}
            if record.status == "queued":
                control.cancel_event.set()
                interrupted = self.tasks.interrupt(task_id, _CANCELLED_TASK_ERROR)
                if control.future is not None:
                    control.future.cancel()
                with self._submission_lock:
                    self._jobs.pop(task_id, None)
                return {"task_id": task_id, "status": interrupted.status}
            if not control.cancel_event.is_set():
                control.cancel_event.set()
                self.tasks.progress(
                    task_id,
                    record.progress["done"],
                    record.progress["total"],
                    "正在停止，等待当前计算步骤结束",
                )
            return {"task_id": task_id, "status": "running", "cancel_requested": True}

    def run(
        self,
        command: RunCommand,
        *,
        task_id: str | None = None,
        control: _ExecutionControl | None = None,
        task_started: bool = False,
    ) -> RunOutcome:
        if not isinstance(command, RunCommand):
            raise ExecutionError(400, {"detail": "Invalid backtest command"})
        if command.entry in _RETIRED_ENTRIES:
            raise ExecutionError(410, {"detail": "Legacy portfolio execution is retired"})
        if command.entry not in _ENTRY_ADAPTERS:
            raise ExecutionError(400, {"detail": "Invalid backtest entry"})
        if type(command.persist) is not bool or not isinstance(command.payload, dict):
            raise ExecutionError(400, {"detail": "Invalid backtest command"})
        if command.entry == "unified" and "persist" in command.payload:
            if command.payload["persist"] is not command.persist:
                raise ExecutionError(400, {"detail": "Conflicting persist values"})
        if command.replay_context is not None:
            try:
                _safe_replay_context(command.replay_context)
            except (TypeError, ValueError):
                raise ExecutionError(400, {"detail": "Invalid replay lineage"}) from None
        replay_validation = None
        if command.replay_validation is not None:
            try:
                if command.replay_context is None:
                    raise ValueError("Replay validation requires replay lineage")
                replay_validation = _validate_replay_validation(command.replay_validation)
            except (TypeError, ValueError):
                raise ExecutionError(400, {"detail": "Invalid replay validation"}) from None
        if command.source_guard is not None:
            raise ExecutionError(410, {"detail": "Signal-linked execution is retired"})
        runtime: dict[str, Any] = {
            "run_store": None,
            "run_record": None,
            "task_id": task_id,
            "request_snapshot": None,
            "adapter_context": None,
        }
        reporter = _TaskProgressReporter(self.tasks, lambda: runtime["task_id"], control)
        try:
            if task_id is not None:
                if not task_started:
                    if control is None:
                        self.tasks.start(task_id)
                    else:
                        with control.lock:
                            if control.cancel_event.is_set():
                                raise BacktestCancelled("用户已停止回测")
                            self.tasks.start(task_id)
                reporter(0, None, "准备：开始已冻结的回测任务")
            effective_entry, effective_payload, configuration = self._resolve_command(command)
            request_snapshot = _make_request_snapshot(
                command,
                effective_entry,
                effective_payload,
                configuration,
            )
            if not command.persist:
                task = self.tasks.create(
                    "backtest",
                    _make_task_snapshot(command, effective_entry, effective_payload, request_snapshot),
                    persist=False,
                    progress_message="准备：创建回测任务",
                )
                runtime["task_id"] = task.task_id
                self.tasks.start(task.task_id)
                reporter(0, None, "准备：正在准备回测输入")

            def open_backtest(
                strategy_name: str,
                scope: dict[str, Any],
                snapshot: dict[str, Any],
            ) -> BacktestRunRecord | None:
                if runtime["run_record"] is not None:
                    raise RuntimeError("Backtest record boundary was entered more than once")
                safe_snapshot = _safe_snapshot(snapshot)
                runtime["request_snapshot"] = safe_snapshot
                if not command.persist:
                    return None
                run_store = BacktestRunStore(self.settings.paths.result_dir)
                run_record = run_store.create(
                    strategy_name,
                    scope,
                    request_snapshot=safe_snapshot,
                )
                runtime["run_store"] = run_store
                runtime["run_record"] = run_record
                if runtime["task_id"] is None:
                    task = self.tasks.create(
                        "backtest",
                        _make_task_snapshot(command, effective_entry, effective_payload, safe_snapshot),
                        persist=True,
                        legacy_ref={"kind": "backtest", "id": run_record.backtest_id},
                        progress_message="准备：回测运行已创建",
                    )
                    runtime["task_id"] = task.task_id
                    self.tasks.start(task.task_id)
                else:
                    self.tasks.bind_legacy_ref(
                        runtime["task_id"],
                        {"kind": "backtest", "id": run_record.backtest_id},
                    )
                reporter(0, None, "准备：开始准备行情数据")
                return run_record

            def update_request_snapshot(snapshot: dict[str, Any]) -> None:
                safe_snapshot = _safe_snapshot(snapshot)
                runtime["request_snapshot"] = safe_snapshot
                run_store = runtime.get("run_store")
                run_record = runtime.get("run_record")
                if command.persist and run_store is not None and run_record is not None:
                    runtime["run_record"] = run_store.update_request_snapshot(run_record, safe_snapshot)

            context = AdapterContext(
                settings=self.settings,
                persist=command.persist,
                command_entry=command.entry,
                effective_entry=effective_entry,
                request_snapshot=request_snapshot,
                _open_backtest=open_backtest,
                _update_request_snapshot=update_request_snapshot,
                is_replay=command.replay_context is not None,
                prepared_settings=command.prepared_settings,
                source_guard=None,
                _progress=reporter,
            )
            runtime["adapter_context"] = context
            adapter = getattr(adapters, _ENTRY_ADAPTERS[effective_entry])
            result_payload = adapter(context, effective_payload, configuration=configuration)
            if not isinstance(result_payload, dict):
                raise TypeError("Backtest adapter must return an object")
            if runtime["task_id"] is None:
                raise RuntimeError("Backtest adapter returned before creating a task")
            reporter.report_stage("整理", "整理回测结果")
            if replay_validation is not None:
                final_lineage = _validate_replay_observation(
                    replay_validation,
                    context.request_snapshot,
                    command.replay_context,
                )
                _persist_replay_lineage(context, final_lineage, persist=command.persist)

            with control.lock if control is not None else nullcontext():
                if control is not None and control.cancel_event.is_set():
                    raise BacktestCancelled("用户已停止回测")
                backtest_id: str | None = None
                if command.persist:
                    run_record = runtime["run_record"]
                    run_store = runtime["run_store"]
                    if run_record is None or run_store is None:
                        raise RuntimeError("Backtest adapter returned before opening its run boundary")
                    reporter.report_stage("保存", "保存回测结果")
                    saved = run_store.save_success(run_record, result_payload)
                    runtime["run_record"] = saved
                    if saved.status is BacktestRunStatus.FAILED:
                        detail = (
                            "结果写盘失败"
                            if command.entry == "unified"
                            else saved.error["message"] if saved.error else "Failed to serialize result"
                        )
                        raise _MappedExecutionFailure(
                            status_code=500,
                            detail=_safe_detail(detail),
                            cause=TypeError("Backtest result could not be serialized"),
                            include_backtest_id=command.entry != "unified",
                        )
                    backtest_id = saved.backtest_id
                else:
                    try:
                        json.dumps(result_payload)
                    except (TypeError, ValueError) as exc:
                        raise _MappedExecutionFailure(
                            status_code=500,
                            detail="Failed to serialize result",
                            cause=exc,
                            include_backtest_id=False,
                        ) from exc
                summary = _safe_task_summary(result_payload)
                result_ref = {"kind": "backtest", "id": backtest_id} if backtest_id else None
                self.tasks.succeed(
                    runtime["task_id"],
                    result_ref=result_ref,
                    summary=summary,
                    final_message="完成：回测结果与任务记录已保存",
                )
            return RunOutcome(
                payload=result_payload,
                backtest_id=backtest_id,
                task_id=runtime["task_id"],
            )
        except BacktestCancelled:
            self._finalize_cancel(runtime)
            raise
        except _MappedExecutionFailure as failure:
            self._finalize_failure(runtime, failure.cause, _task_error(failure.detail))
            body = {"detail": _safe_detail(failure.detail)}
            if failure.body_extra:
                body.update(_safe_snapshot(failure.body_extra))
            run_record = runtime["run_record"]
            backtest_id = run_record.backtest_id if run_record is not None else None
            if failure.include_backtest_id and backtest_id is not None:
                body["backtest_id"] = backtest_id
            raise ExecutionError(
                failure.status_code,
                body,
                task_id=runtime["task_id"],
                backtest_id=backtest_id,
            ) from failure.cause
        except ExecutionError as exc:
            detail = exc.response_body.get("detail")
            self._finalize_failure(
                runtime,
                exc,
                _task_error(detail if isinstance(detail, str) else "Backtest execution failed"),
            )
            raise
        except ExpectedSourceChanged as exc:
            self._finalize_failure(runtime, exc, _task_error(str(exc)))
            raise ExecutionError(
                409,
                {"detail": "The strategy source changed after preview", "code": "strategy_source_changed"},
                task_id=runtime["task_id"],
            ) from exc
        except Exception as exc:
            status_code = _exception_status(exc)
            detail = _safe_detail(str(exc)) or "Backtest execution failed"
            self._finalize_failure(runtime, exc, _task_error(detail))
            body: dict[str, Any] = {"detail": detail}
            run_record = runtime["run_record"]
            backtest_id = run_record.backtest_id if run_record is not None else None
            if backtest_id is not None:
                body["backtest_id"] = backtest_id
            raise ExecutionError(
                status_code,
                body,
                task_id=runtime["task_id"],
                backtest_id=backtest_id,
            ) from exc

    def _resolve_command(self, command: RunCommand) -> tuple[str, dict[str, Any], Any | None]:
        if command.configuration_id is not None:
            raise _MappedExecutionFailure(410, "Saved configuration execution is retired; select an active source", ValueError("Saved configuration execution is retired"), include_backtest_id=False)
        if command.revision is not None or command.allow_source_drift:
            raise _MappedExecutionFailure(410, "Saved configuration revisions are retired", ValueError("Saved configuration revisions are retired"), include_backtest_id=False)
        return command.entry, copy.deepcopy(command.payload), None
    def _finalize_cancel(self, runtime: dict[str, Any]) -> None:
        run_record = runtime.get("run_record")
        run_store = runtime.get("run_store")
        if run_record is not None and run_store is not None and run_record.status is BacktestRunStatus.RUNNING:
            try:
                runtime["run_record"] = run_store.save_failure(
                    run_record,
                    {"type": "user_cancelled", "message": "用户已停止回测"},
                )
            except Exception:
                pass
        task_id = runtime.get("task_id")
        if task_id:
            try:
                self.tasks.interrupt(task_id, _CANCELLED_TASK_ERROR)
            except Exception:
                pass

    def _finalize_failure(
        self,
        runtime: dict[str, Any],
        error: BaseException,
        task_error: dict[str, str] | None = None,
    ) -> None:
        run_record = runtime.get("run_record")
        run_store = runtime.get("run_store")
        if (
            run_record is not None
            and run_store is not None
            and run_record.status in {BacktestRunStatus.RUNNING, BacktestRunStatus.SUCCESS}
        ):
            try:
                runtime["run_record"] = run_store.save_failure(run_record, error)
            except Exception:
                pass
        task_id = runtime.get("task_id")
        if task_id:
            try:
                self.tasks.fail(task_id, task_error if task_error is not None else error)
            except Exception:
                pass



def _command_fingerprint(command: RunCommand) -> str:
    if not isinstance(command, RunCommand):
        raise ExecutionError(400, {"detail": "Invalid backtest command"})
    canonical = {
        "entry": command.entry,
        "payload": command.payload,
        "persist": command.persist,
        "configuration_id": command.configuration_id,
        "revision": command.revision,
        "allow_source_drift": command.allow_source_drift,
        "replay_context": command.replay_context,
        "source_guard": command.source_guard,
        "replay_validation": command.replay_validation,
    }
    try:
        raw = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        raise ExecutionError(400, {"detail": "Invalid backtest command"}) from None
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _make_submission_task_snapshot(
    command: RunCommand,
    fingerprint: str,
    *,
    submission_summary: dict[str, Any] | None = None,
    request_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if submission_summary is None:
        summary: dict[str, Any] = {
            "entry": command.entry,
            "persist": command.persist,
            "payload": command.payload,
            "configuration_id": command.configuration_id,
            "revision": command.revision,
            "allow_source_drift": command.allow_source_drift,
            "replay_context": command.replay_context,
            "replay_validation": command.replay_validation,
        }
    else:
        summary = copy.deepcopy(submission_summary)
    snapshot = {
        "submission": summary,
        "submission_fingerprint": fingerprint,
    }
    if request_snapshot is not None:
        snapshot["request_snapshot"] = request_snapshot
    return _task_metadata(snapshot)


def _prepared_submission_snapshot(command: RunCommand, settings: Settings) -> dict[str, Any] | None:
    prepared = command.prepared_settings
    if not isinstance(prepared, ResolvedRunSettings):
        return None
    return adapters.prepared_snapshot(prepared, settings)


def _task_error(detail: Any) -> dict[str, str]:
    message = _safe_detail(detail) if isinstance(detail, str) else "Backtest execution failed"
    return {"code": "backtest_failed", "message": (message or "Backtest execution failed")[:500]}


def _exception_status(error: BaseException) -> int:
    if isinstance(error, StrategyRetiredError):
        return 410
    if isinstance(error, StrategyNotFoundError):
        return 404
    if isinstance(error, ValueError):
        return 400
    return 500



def get_backtest_execution_service(app: Any) -> BacktestExecutionService:
    """Reuse an app-lifetime executor and the TaskService wired by the app owner."""
    service = getattr(app.state, "backtest_execution_service", None)
    if service is None:
        service = BacktestExecutionService(app.state.settings, app.state.task_service)
        app.state.backtest_execution_service = service
    return service


def _make_request_snapshot(
    command: RunCommand,
    effective_entry: str,
    effective_payload: dict[str, Any],
    configuration: Any | None,
) -> dict[str, Any]:
    reasons: set[str] = {"data_fingerprint_unavailable"}
    if configuration is None:
        reasons.update({"engine_fingerprint_unavailable", "strategy_revision_unavailable"})
    original_reasons: set[str] = set()
    safe_original = _filter_public(command.payload, original_reasons)
    effective_reasons: set[str] = set()
    safe_effective = _filter_public(effective_payload, effective_reasons)
    reasons.update(original_reasons)
    reasons.update(effective_reasons)
    source = _extract_inline_source(command.payload)
    source_fingerprint = hashlib.sha256(source.encode("utf-8")).hexdigest() if source else None
    if source and configuration is None:
        reasons.add("source_snapshot_unversioned")

    config_snapshot: dict[str, Any] | None = None
    if configuration is not None:
        snapshot_method = getattr(configuration, "to_snapshot", None)
        raw_snapshot = snapshot_method() if callable(snapshot_method) else {}
        config_reasons: set[str] = set()
        config_snapshot = _filter_public(raw_snapshot, config_reasons)
        reasons.update(config_reasons)
        config_source_fp = getattr(configuration, "source_fingerprint", None)
        engine_fp = getattr(configuration, "engine_fingerprint", None)
        if config_source_fp:
            config_snapshot["source_fingerprint"] = config_source_fp
        if engine_fp:
            config_snapshot["engine_fingerprint"] = engine_fp
            reasons.discard("engine_fingerprint_unavailable")
        if getattr(configuration, "revision", None):
            reasons.discard("strategy_revision_unavailable")
        if getattr(configuration, "drift", None):
            reasons.add("source_or_engine_drift_allowed")

    snapshot: dict[str, Any] = {
        "schema_version": 1,
        "command_entry": command.entry,
        "effective_adapter_entry": effective_entry,
        "request": safe_original,
        "effective_request": safe_effective,
        "data_provenance": {
            "schema_version": 1,
            "verification": "unavailable",
            "price_source": "unknown",
            "inputs": [],
            "effective_scope": {},
            "reason_codes": ["unverified_data_provenance"],
        },
        "replayability": {"status": "incomplete", "reason_codes": sorted(reasons)},
    }
    if configuration is not None:
        snapshot["configuration"] = config_snapshot
    if source_fingerprint:
        snapshot["source_fingerprint"] = source_fingerprint
    if configuration is not None:
        source_fp = getattr(configuration, "source_fingerprint", None)
        engine_fp = getattr(configuration, "engine_fingerprint", None)
        if source_fp:
            snapshot["source_fingerprint"] = source_fp
        if engine_fp:
            snapshot["engine_fingerprint"] = engine_fp
    if command.replay_context is not None:
        snapshot["lineage"] = _safe_replay_context(command.replay_context)
    return _safe_snapshot(snapshot)


def _safe_replay_context(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) - {"reference_versions"} != {
        "source_backtest_id",
        "mode",
        "accepted_changes",
        "drift",
    }:
        raise ValueError("Replay lineage fields are invalid")
    source_id = validate_backtest_id(value["source_backtest_id"])
    if value["mode"] not in {"exact", "derived"}:
        raise ValueError("Replay mode is invalid")
    changes = value["accepted_changes"]
    if not isinstance(changes, dict) or set(changes) != {"data", "source"}:
        raise ValueError("Accepted replay changes are invalid")
    if any(type(changes[key]) is not bool for key in ("data", "source")):
        raise ValueError("Accepted replay changes are invalid")
    drift = value["drift"]
    if not isinstance(drift, list) or len(drift) > 100:
        raise ValueError("Replay drift list is invalid")
    safe_drift: list[dict[str, str]] = []
    safe_identity = re.compile(r"[A-Za-z0-9_.=:/-]{1,256}\Z", re.ASCII)
    safe_reason = re.compile(r"[a-z0-9_]{1,80}\Z", re.ASCII)
    safe_hash = re.compile(r"[a-f0-9]{64}\Z", re.ASCII)
    for item in drift:
        if not isinstance(item, dict) or set(item) != {"component", "identity", "expected", "actual", "reason"}:
            raise ValueError("Replay drift item is invalid")
        component = item["component"]
        identity = item["identity"]
        reason = item["reason"]
        if component not in {"data", "source"}:
            raise ValueError("Replay drift component is invalid")
        if (
            not isinstance(identity, str)
            or not safe_identity.fullmatch(identity)
            or any(part in {".", ".."} for part in identity.split("/"))
            or identity.startswith("/")
        ):
            raise ValueError("Replay drift identity is invalid")
        if not isinstance(reason, str) or not safe_reason.fullmatch(reason):
            raise ValueError("Replay drift reason is invalid")
        values: dict[str, str] = {}
        for key in ("expected", "actual"):
            candidate = item[key]
            if candidate in {"unknown", "missing"}:
                values[key] = candidate
            elif isinstance(candidate, str) and safe_hash.fullmatch(candidate):
                values[key] = candidate
            else:
                raise ValueError("Replay drift fingerprint is invalid")
        safe_drift.append(
            {
                "component": component,
                "identity": identity,
                **values,
                "reason": reason,
            }
        )
    versions = value.get("reference_versions", {})
    if not isinstance(versions, dict) or any(
        not isinstance(key, str) or not re.fullmatch(r"(?:members|valuation|sw|tracking|all):[a-zA-Z0-9_.]+", key)
        or not isinstance(digest, str) or not safe_hash.fullmatch(digest)
        for key, digest in versions.items()
    ):
        raise ValueError("Invalid reference versions")
    return {
        **({"reference_versions": dict(versions)} if versions else {}),
        "source_backtest_id": source_id,
        "mode": value["mode"],
        "accepted_changes": {"data": changes["data"], "source": changes["source"]},
        "drift": safe_drift,
    }


_REPLAY_VALIDATION_KEYS = {
    "schema_version",
    "source_backtest_id",
    "allow_data_change",
    "allow_source_change",
    "expected_data_provenance",
    "expected_source_fingerprint",
    "expected_engine_fingerprint",
}


def _validate_replay_validation(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != _REPLAY_VALIDATION_KEYS:
        raise ValueError("Replay validation fields are invalid")
    if value["schema_version"] != 1:
        raise ValueError("Replay validation version is invalid")
    source_id = validate_backtest_id(value["source_backtest_id"])
    for key in ("allow_data_change", "allow_source_change"):
        if type(value[key]) is not bool:
            raise ValueError("Replay permissions are invalid")
    for key in ("expected_source_fingerprint", "expected_engine_fingerprint"):
        candidate = value[key]
        if candidate is not None and (not isinstance(candidate, str) or not re.fullmatch(r"[a-f0-9]{64}", candidate)):
            raise ValueError("Replay source fingerprint is invalid")
    expected_data = value["expected_data_provenance"]
    if expected_data is not None:
        expected_data = validate_public_dict(expected_data, label="replay_data_provenance")
        if (
            not isinstance(expected_data, dict)
            or expected_data.get("schema_version") != 1
            or expected_data.get("verification") not in {"content", "metadata_only", "unavailable"}
            or not isinstance(expected_data.get("inputs"), list)
            or len(expected_data["inputs"]) > 512
        ):
            raise ValueError("Replay data evidence is invalid")
        for item in expected_data["inputs"]:
            _validate_replay_input(item)
    return {
        "schema_version": 1,
        "source_backtest_id": source_id,
        "allow_data_change": value["allow_data_change"],
        "allow_source_change": value["allow_source_change"],
        "expected_data_provenance": expected_data,
        "expected_source_fingerprint": value["expected_source_fingerprint"],
        "expected_engine_fingerprint": value["expected_engine_fingerprint"],
    }


def _validate_replay_input(value: Any) -> tuple[str, str, str, str]:
    if not isinstance(value, dict):
        raise ValueError("Replay data input is invalid")
    root = value.get("root")
    path = value.get("path")
    role = value.get("role")
    digest = value.get("sha256")
    if root not in {"data", "amv_data"} or not isinstance(path, str) or not isinstance(role, str):
        raise ValueError("Replay data identity is invalid")
    if (
        not path
        or path.startswith("/")
        or "\\" in path
        or any(part in {"", ".", ".."} for part in path.split("/"))
        or not re.fullmatch(r"[A-Za-z0-9_.=/:-]{1,256}", path, re.ASCII)
        or not re.fullmatch(r"[a-z0-9_]{1,80}", role, re.ASCII)
    ):
        raise ValueError("Replay data path is invalid")
    if digest is not None and (not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest, re.ASCII)):
        raise ValueError("Replay data digest is invalid")
    identity = f"{root}:{path}:{role}"
    if not re.fullmatch(r"[A-Za-z0-9_.=:/-]{1,512}", identity, re.ASCII):
        raise ValueError("Replay data identity is invalid")
    return root, path, role, digest if isinstance(digest, str) else "unknown"


def _validate_replay_observation(
    validation: dict[str, Any],
    actual_snapshot: dict[str, Any],
    initial_lineage: Any,
) -> dict[str, Any]:
    lineage = _safe_replay_context(initial_lineage)
    expected = validation.get("expected_data_provenance")
    actual = actual_snapshot.get("data_provenance") if isinstance(actual_snapshot, dict) else None
    expected_verification = expected.get("verification") if isinstance(expected, dict) else "unavailable"
    actual_verification = actual.get("verification") if isinstance(actual, dict) else "unavailable"
    expected_inputs: dict[tuple[str, str, str], str] = {}
    actual_inputs: dict[tuple[str, str, str], str] = {}
    for target, provenance in ((expected_inputs, expected), (actual_inputs, actual)):
        raw_inputs = provenance.get("inputs") if isinstance(provenance, dict) else None
        if not isinstance(raw_inputs, list):
            continue
        for item in raw_inputs:
            try:
                root, path, role, digest = _validate_replay_input(item)
            except ValueError:
                continue
            target[(root, path, role)] = digest

    observed_drift: list[dict[str, str]] = []
    if expected_verification != "content" or actual_verification != "content":
        observed_drift.append(
            {
                "component": "data",
                "identity": "provenance",
                "expected": "unknown",
                "actual": "unknown",
                "reason": "unverified_data_provenance",
            }
        )
    for key in sorted(set(expected_inputs) | set(actual_inputs)):
        expected_hash = expected_inputs.get(key, "missing")
        actual_hash = actual_inputs.get(key, "missing")
        if expected_hash == actual_hash and expected_hash not in {"unknown", "missing"}:
            continue
        root, path, role = key
        observed_drift.append(
            {
                "component": "data",
                "identity": f"{root}:{path}:{role}",
                "expected": expected_hash,
                "actual": actual_hash,
                "reason": (
                    "unverified_data_provenance"
                    if "unknown" in {expected_hash, actual_hash}
                    else "input_missing"
                    if "missing" in {expected_hash, actual_hash}
                    else "content_changed"
                ),
            }
        )

    for key, expected_hash in (
        ("source_fingerprint", validation.get("expected_source_fingerprint")),
        ("engine_fingerprint", validation.get("expected_engine_fingerprint")),
    ):
        actual_hash = actual_snapshot.get(key) if isinstance(actual_snapshot, dict) else None
        expected_value = expected_hash if isinstance(expected_hash, str) else "unknown"
        actual_value = actual_hash if isinstance(actual_hash, str) and re.fullmatch(r"[a-f0-9]{64}", actual_hash) else "unknown"
        if expected_value == actual_value and expected_value != "unknown":
            continue
        observed_drift.append(
            {
                "component": "source",
                "identity": key,
                "expected": expected_value,
                "actual": actual_value,
                "reason": "fingerprint_changed" if "unknown" not in {expected_value, actual_value} else "fingerprint_unavailable",
            }
        )

    combined_drift: dict[tuple[str, str, str, str, str], dict[str, str]] = {}
    for item in [*lineage["drift"], *observed_drift]:
        combined_drift[
            (item["component"], item["identity"], item["expected"], item["actual"], item["reason"])
        ] = item
    drift = list(combined_drift.values())
    data_changed = (
        expected_verification != "content"
        or actual_verification != "content"
        or any(item["component"] == "data" for item in observed_drift)
    )
    source_changed = any(item["component"] == "source" for item in observed_drift)
    required_permissions = []
    if data_changed and not validation["allow_data_change"]:
        required_permissions.append("allow_data_change")
    if source_changed and not validation["allow_source_change"]:
        required_permissions.append("allow_source_change")
    if required_permissions:
        reasons = []
        if data_changed:
            reasons.append("data_changed_during_execution")
        if source_changed:
            reasons.append("source_changed_during_execution")
        raise _MappedExecutionFailure(
            status_code=409,
            detail="Replay inputs changed or became unverifiable during execution",
            cause=ValueError("Replay execution evidence did not match its parent"),
            body_extra={
                "code": "replay_drift",
                "reason_codes": reasons,
                "drift": drift,
                "required_permissions": required_permissions,
            },
        )

    accepted = lineage["accepted_changes"]
    accepted_data = accepted["data"] or (data_changed and validation["allow_data_change"])
    accepted_source = accepted["source"] or (source_changed and validation["allow_source_change"])
    return _safe_replay_context(
        {
            "source_backtest_id": validation["source_backtest_id"],
            "reference_versions": lineage.get("reference_versions", {}),
            "mode": "derived" if accepted_data or accepted_source else "exact",
            "accepted_changes": {"data": accepted_data, "source": accepted_source},
            "drift": drift,
        }
    )


def _persist_replay_lineage(
    context: AdapterContext,
    lineage: dict[str, Any],
    *,
    persist: bool,
) -> None:
    snapshot = copy.deepcopy(context.request_snapshot)
    snapshot["lineage"] = lineage
    safe_snapshot = _safe_snapshot(snapshot)
    context.request_snapshot = safe_snapshot
    if persist:
        updater = context._update_request_snapshot
        if updater is None:
            raise RuntimeError("Replay lineage persistence is unavailable")
        # Unlike optional run metadata, final replay lineage is part of the
        # success contract and must be durable before saving a successful run.
        updater(safe_snapshot)



def _make_task_snapshot(
    command: RunCommand,
    effective_entry: str,
    effective_payload: dict[str, Any],
    request_snapshot: dict[str, Any],
) -> dict[str, Any]:
    snapshot: dict[str, Any] = {
        "entry": command.entry,
        "effective_adapter_entry": effective_entry,
    }
    for key in ("configuration_id", "revision"):
        value = getattr(command, key)
        if value:
            snapshot[key] = value
    request = request_snapshot.get("request")
    if isinstance(request, dict):
        snapshot["request"] = request
    else:
        request = request_snapshot.get("effective_request", {})
    effective_strategy = request_snapshot.get("effective_strategy")
    if isinstance(effective_strategy, dict):
        if effective_strategy.get("name"):
            snapshot["strategy_name"] = effective_strategy["name"]
        if effective_strategy.get("params"):
            snapshot["params"] = effective_strategy["params"]
    effective_universe = request_snapshot.get("effective_universe")
    if isinstance(effective_universe, list) and effective_universe:
        snapshot["universe"] = effective_universe
    effective_scope = request_snapshot.get("effective_scope")
    if isinstance(effective_scope, dict):
        for key in ("start_date", "end_date"):
            if effective_scope.get(key):
                snapshot[key] = effective_scope[key]
    if isinstance(request, dict):
        strategy = request.get("strategy")
        if isinstance(strategy, dict):
            for key in ("name", "key", "params", "universe"):
                if strategy.get(key) is not None:
                    snapshot[{"name": "strategy_name", "key": "strategy_name", "params": "params", "universe": "universe"}[key]] = strategy[key]
        elif request.get("strategy_name"):
            snapshot["strategy_name"] = request["strategy_name"]
            if request.get("params"):
                snapshot["params"] = request["params"]
        scope = request.get("scope")
        if isinstance(scope, dict):
            for key in ("start_date", "end_date"):
                if scope.get(key):
                    snapshot[key] = scope[key]
            if scope.get("assets"):
                snapshot["universe"] = [
                    f"{item.get('asset_type')}:{item.get('code')}"
                    for item in scope["assets"]
                    if isinstance(item, dict) and item.get("asset_type") and item.get("code")
                ]
        for key in ("start_date", "end_date"):
            if request.get(key):
                snapshot[key] = request[key]
        for key in ("initial_cash", "adjust"):
            if key in request and request[key] is not None:
                snapshot[key] = request[key]
        universe = request.get("universe")
        if isinstance(universe, list) and universe:
            snapshot["universe"] = universe
    return _task_metadata(snapshot)


def _task_metadata(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Keep progress records small. The linked experiment owns the full frozen inputs."""
    public = _safe_snapshot(snapshot)

    def compact(node: dict[str, Any]) -> None:
        for key, value in list(node.items()):
            if key in {"universe", "assets"} and isinstance(value, list) and len(value) > 128:
                encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                node[key + "_ref"] = {"count": len(value), "sha256": hashlib.sha256(encoded.encode()).hexdigest()}
                del node[key]
            elif isinstance(value, dict) and key != "params":
                compact(value)

    compact(public)
    return public


def _safe_snapshot(value: Any) -> dict[str, Any]:
    reasons: set[str] = set()
    try:
        safe = _filter_public(value, reasons)
    except TaskValidationError:
        return {
            "schema_version": 1,
            "request_metadata_status": "omitted_unsafe_fields",
            "replayability": {"status": "incomplete", "reason_codes": ["unsafe_metadata_omitted"]},
        }
    if not isinstance(safe, dict):
        return {"schema_version": 1}
    replayability = safe.get("replayability")
    if isinstance(replayability, dict) and reasons:
        reason_codes = set(replayability.get("reason_codes", []))
        reason_codes.update(reasons)
        replayability["reason_codes"] = sorted(reason_codes)
        replayability["status"] = "incomplete"
    return safe


def _filter_public(value: Any, reasons: set[str], *, _path: tuple[str, ...] = ()) -> Any:
    if len(_path) > 32:
        raise TaskValidationError("Request metadata is nested too deeply")
    if isinstance(value, dict):
        output: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                reasons.add("unsafe_metadata_omitted")
                continue
            if key.casefold() == "source":
                if _path[-2:] == ("lineage", "accepted_changes") and type(item) is bool:
                    output[key] = item
                    continue
                if item is not None and item != "":
                    reasons.add("raw_source_omitted")
                continue
            if is_sensitive_key(key):
                reasons.add("unsafe_metadata_omitted")
                if "source" in re.sub(r"[^a-z0-9]", "", key.casefold()):
                    reasons.add("raw_source_omitted")
                continue
            if key.casefold() in {"amv_path", "calendar_path", "price_path"} and isinstance(item, str):
                output[key] = "<protected path>"
                continue
            filtered = _filter_public(item, reasons, _path=(*_path, key))
            if filtered is not _OMIT:
                output[key] = filtered
        return output
    if isinstance(value, list):
        output = []
        for item in value:
            filtered = _filter_public(item, reasons, _path=(*_path, "[]"))
            if filtered is not _OMIT:
                output.append(filtered)
        return output
    if value is None or type(value) in {bool, int, float, str}:
        try:
            validate_public_scalar(value, label="metadata")
            return value
        except TaskValidationError:
            reasons.add("unsafe_metadata_omitted")
            return _OMIT
    reasons.add("unsafe_metadata_omitted")
    return _OMIT


def _extract_inline_source(value: Any) -> str | None:
    if not isinstance(value, dict):
        return None
    strategy = value.get("strategy")
    if not isinstance(strategy, dict):
        return None
    source = strategy.get("source")
    return source if isinstance(source, str) and source else None


def _safe_task_summary(result_payload: dict[str, Any]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    strategy_name = result_payload.get("strategy_name")
    if isinstance(strategy_name, str):
        summary["strategy_name"] = strategy_name
    metrics = result_payload.get("metrics")
    if isinstance(metrics, dict):
        for key in ("total_return", "max_drawdown", "trade_count", "cagr"):
            value = metrics.get(key)
            if type(value) in {int, float}:
                summary[key] = value
    return _safe_snapshot(summary)


def _safe_detail(value: Any) -> str:
    message = str(value)
    try:
        validate_public_dict({"detail": message}, label="error detail")
    except TaskValidationError:
        return "Backtest execution failed"
    return message
