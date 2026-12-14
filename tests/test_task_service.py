from __future__ import annotations

import json
import os
import socket
from types import SimpleNamespace
from datetime import datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes.tasks import router as tasks_router
from app.tasks import service as service_module
from app.tasks.service import (
    TaskNotFoundError,
    TaskOwnershipError,
    TaskPersistenceError,
    TaskService,
    TaskTransitionError,
    TaskValidationError,
)


_SECRET = "TASK_TEST_SENTINEL_TOKEN_9f7d"


def _task_file(result_dir: Path, task_id: str) -> Path:
    return result_dir / "tasks" / f"{task_id}.json"


def _rewrite_owner(result_dir: Path, task_id: str, **changes: object) -> dict[str, object]:
    path = _task_file(result_dir, task_id)
    document = json.loads(path.read_text(encoding="utf-8"))
    owner = dict(document["_owner"])
    owner.update(changes)
    document["_owner"] = owner
    path.write_text(json.dumps(document), encoding="utf-8")
    return owner


def test_lifecycle_progress_terminal_idempotence_and_utc_timestamps(tmp_path: Path) -> None:
    result_dir = tmp_path / "results"
    service = TaskService(result_dir)

    queued = service.create(
        "backtest",
        {"strategy_id": "ma5-cross", "universe_version": "20261207"},
        legacy_ref={"kind": "backtest", "id": "legacy-42"},
    )
    assert queued.status == "queued"
    assert queued.schema_version == 1
    assert queued.started_at is None
    assert queued.finished_at is None
    assert queued.created_at.endswith("+00:00")
    assert datetime.fromisoformat(queued.created_at).utcoffset().total_seconds() == 0

    running = service.start(queued.task_id)
    assert running.status == "running"
    assert running.started_at is not None
    assert running.started_at.endswith("+00:00")
    progress = service.progress(queued.task_id, 2, 5, "evaluating")
    assert progress.progress == {"done": 2, "total": 5, "message": "evaluating"}
    with pytest.raises(TaskValidationError):
        service.progress(queued.task_id, 1, 5, "backwards")
    assert service.get(queued.task_id).progress["done"] == 2

    terminal = service.succeed(
        queued.task_id,
        result_ref={"kind": "backtest", "id": "run-opaque-7"},
        summary={"total_return": 0.12, "completed": True},
    )
    assert terminal.status == "succeeded"
    assert terminal.finished_at is not None
    assert service.succeed(
        queued.task_id,
        result_ref={"kind": "backtest", "id": "run-opaque-7"},
        summary={"total_return": 0.12, "completed": True},
    ) == terminal
    with pytest.raises(TaskTransitionError):
        service.start(queued.task_id)
    with pytest.raises(TaskTransitionError):
        service.fail(queued.task_id, RuntimeError("another terminal state"))


def test_fail_from_queued_is_terminal_and_safe_exception_text_is_redacted(tmp_path: Path) -> None:
    service = TaskService(tmp_path / "results")
    record = service.create("screen", {"preset_id": "liquid"})

    failed = service.fail(record.task_id, RuntimeError(f"request failed with token={_SECRET}"))

    assert failed.status == "failed"
    assert failed.finished_at is not None
    assert failed.error == {"type": "RuntimeError", "message": "Task failed"}
    assert _SECRET not in repr(failed.to_dict())
    saved = _task_file(tmp_path / "results", record.task_id).read_text(encoding="utf-8")
    assert _SECRET not in saved
    assert service.fail(record.task_id, RuntimeError("different private details")) == failed
    with pytest.raises(TaskTransitionError):
        service.succeed(record.task_id)


def test_persist_false_stays_in_memory_and_creates_no_result_directories(tmp_path: Path) -> None:
    result_dir = tmp_path / "results"
    service = TaskService(result_dir)

    record = service.create("signal", {"as_of": "20261201"}, persist=False)
    assert service.get(record.task_id) == record
    assert [item.task_id for item in service.list()] == [record.task_id]
    assert not result_dir.exists()

    restarted = TaskService(result_dir)
    with pytest.raises(TaskNotFoundError):
        restarted.get(record.task_id)
    assert not result_dir.exists()


def test_persist_false_public_records_are_defensive_copies(tmp_path: Path) -> None:
    result_dir = tmp_path / "results"
    service = TaskService(result_dir)

    def poison(record) -> None:
        record.progress["done"] = -100
        record.input_snapshot["nested"]["version"] = _SECRET
        record._owner["instance_id"] = _SECRET
        if record.summary is not None:
            record.summary["nested"]["label"] = _SECRET

    created = service.create("signal", {"nested": {"version": "safe"}}, persist=False)
    task_id = created.task_id
    poison(created)

    current = service.get(task_id)
    assert current.progress["done"] == 0
    assert current.input_snapshot == {"nested": {"version": "safe"}}
    assert current._owner["instance_id"] != _SECRET
    assert _SECRET not in json.dumps(current.to_dict())

    poison(service.get(task_id))
    poison(service.list()[0])
    assert service.get(task_id).input_snapshot == {"nested": {"version": "safe"}}
    assert service.get(task_id).progress["done"] == 0

    started = service.start(task_id)
    poison(started)
    assert service.get(task_id).status == "running"
    assert service.get(task_id).progress["done"] == 0

    progressed = service.progress(task_id, 1, 2, "working")
    poison(progressed)
    assert service.get(task_id).progress == {"done": 1, "total": 2, "message": "working"}

    succeeded = service.succeed(task_id, summary={"nested": {"label": "safe summary"}})
    poison(succeeded)
    final = service.get(task_id)
    assert final.summary == {"nested": {"label": "safe summary"}}
    assert final.input_snapshot == {"nested": {"version": "safe"}}
    assert _SECRET not in json.dumps(final.to_dict())
    assert not result_dir.exists()


def test_persisted_records_load_and_list_filters_are_validated(tmp_path: Path) -> None:
    result_dir = tmp_path / "results"
    service = TaskService(result_dir)
    first = service.create("backtest", {"strategy_id": "one"})
    second = service.create("screen", {"preset_id": "two"})
    service.start(second.task_id)
    service.succeed(second.task_id, summary={"count": 3})

    restarted = TaskService(result_dir)
    assert restarted.get(first.task_id).status == "queued"
    assert [item.task_id for item in restarted.list(kind="screen", status="succeeded", limit=1)] == [second.task_id]
    assert len(restarted.list(limit=1)) == 1
    with pytest.raises(TaskValidationError):
        restarted.list(kind="unknown")
    with pytest.raises(TaskValidationError):
        restarted.list(status="active")
    with pytest.raises(TaskValidationError):
        restarted.list(limit=0)
    with pytest.raises(TaskValidationError):
        restarted.list(limit=501)


def test_relative_result_dir_resolves_under_project_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_module, "PROJECT_ROOT", tmp_path)
    service = TaskService("results")

    record = service.create("signal", {"as_of": "20261201"})

    assert _task_file(tmp_path / "results", record.task_id).is_file()


def test_absent_and_path_like_ids_are_handled_without_path_access(tmp_path: Path) -> None:
    result_dir = tmp_path / "results"
    service = TaskService(result_dir)
    (result_dir / "backtests").mkdir(parents=True)
    backtest_path = result_dir / "backtests" / "untouched.json"
    backtest_path.write_text('{"sentinel":"keep"}', encoding="utf-8")
    original = backtest_path.read_bytes()

    with pytest.raises(TaskNotFoundError):
        service.get("missing-task-id")
    for unsafe_id in ("../untouched", r"C:\secrets", "/etc/passwd"):
        with pytest.raises(TaskValidationError):
            service.get(unsafe_id)
    assert backtest_path.read_bytes() == original


@pytest.mark.parametrize(
    "snapshot",
    [
        {"token": _SECRET},
        {"nested": {"Authorization": _SECRET}},
        {"headers": {"X-Api-Key": _SECRET}},
        {"QUANT_ENV": {"ACCESS_TOKEN": _SECRET}},
        {"env_vars": {"PRIVATE": _SECRET}},
        {"url": f"https://user:{_SECRET}@example.invalid/private"},
        {"query": f"https://example.invalid/?access_token={_SECRET}"},
        {"raw_strategy_source": "secret strategy text"},
    ],
)
def test_sensitive_input_snapshots_are_rejected_before_persistence(tmp_path: Path, snapshot: dict) -> None:
    result_dir = tmp_path / "results"
    service = TaskService(result_dir)

    with pytest.raises(TaskValidationError) as raised:
        service.create("backtest", snapshot)

    assert _SECRET not in str(raised.value)
    assert not (result_dir / "tasks").exists()


def test_json_shape_summary_progress_and_references_are_validated_before_mutation(tmp_path: Path) -> None:
    service = TaskService(tmp_path / "results")
    record = service.create("data_update", {"trade_date": "20261201"})
    running = service.start(record.task_id)

    with pytest.raises(TaskValidationError):
        service.create("unknown", {})
    with pytest.raises(TaskValidationError):
        service.create("signal", {"value": object()})
    with pytest.raises(TaskValidationError):
        service.progress(record.task_id, -1)
    with pytest.raises(TaskValidationError):
        service.progress(record.task_id, 2, 1)
    with pytest.raises(TaskValidationError):
        service.succeed(record.task_id, result_ref={"kind": "backtest", "id": "../outside"})
    with pytest.raises(TaskValidationError):
        service.succeed(record.task_id, summary={"nested": {"password": _SECRET}})

    assert service.get(record.task_id) == running
    assert service.progress(record.task_id, 0, None, "waiting").progress == {
        "done": 0, "total": None, "message": "waiting"
    }


def test_caller_safe_error_dict_is_limited_and_sanitized(tmp_path: Path) -> None:
    service = TaskService(tmp_path / "results")
    record = service.create("screen", {})
    service.start(record.task_id)

    with pytest.raises(TaskValidationError):
        service.fail(record.task_id, {"code": "failed", "message": f"token={_SECRET}"})
    assert service.get(record.task_id).status == "running"

    with pytest.raises(TaskValidationError):
        service.fail(record.task_id, {"code": "failed", "message": "safe", "traceback": "private"})
    assert service.get(record.task_id).status == "running"

    failed = service.fail(record.task_id, {"code": "worker_failed", "message": "safe caller summary"})
    assert failed.error == {"code": "worker_failed", "message": "safe caller summary"}
    assert _SECRET not in repr(failed.to_dict())


def test_failed_atomic_json_write_keeps_previous_record_and_memory_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.tasks import store as store_module

    result_dir = tmp_path / "results"
    service = TaskService(result_dir)
    record = service.create("backtest", {})
    running = service.start(record.task_id)
    path = _task_file(result_dir, record.task_id)
    previous_bytes = path.read_bytes()

    def fail_replace(source: object, target: object) -> None:
        raise OSError("disk failed")

    monkeypatch.setattr(store_module.os, "replace", fail_replace)
    with pytest.raises(TaskPersistenceError):
        service.succeed(record.task_id, summary={"ok": True})

    assert path.read_bytes() == previous_bytes
    assert json.loads(previous_bytes)["status"] == "running"
    assert service.get(record.task_id) == running


def test_corrupt_persisted_public_payload_is_rejected_before_returning(tmp_path: Path) -> None:
    result_dir = tmp_path / "results"
    service = TaskService(result_dir)
    record = service.create("backtest", {"strategy_id": "safe-id"})
    path = _task_file(result_dir, record.task_id)
    document = json.loads(path.read_text(encoding="utf-8"))
    document["input_snapshot"] = {"token": _SECRET}
    path.write_text(json.dumps(document), encoding="utf-8")

    restarted = TaskService(result_dir)

    with pytest.raises(TaskPersistenceError):
        restarted.get(record.task_id)
    with pytest.raises(TaskPersistenceError):
        restarted.list()


def test_reconcile_marks_only_same_host_provably_dead_owner_interrupted(tmp_path: Path) -> None:
    result_dir = tmp_path / "results"
    creator = TaskService(result_dir)
    task = creator.create("data_update", {"trade_date": "20261201"})
    creator.start(task.task_id)
    _rewrite_owner(
        result_dir,
        task.task_id,
        host=socket.gethostname(),
        pid=999999999,
        process_identity="dead-start-marker",
        instance_id="prior-instance",
    )
    preexisting = result_dir / "backtests" / "historic.json"
    preexisting.parent.mkdir(parents=True)
    preexisting.write_bytes(b'{"historic":"must remain byte-identical"}')
    original_history = preexisting.read_bytes()

    reconciler = TaskService(result_dir, owner_probe=lambda owner: False)
    changed = reconciler.reconcile_interrupted()

    assert changed == [task.task_id]
    assert reconciler.get(task.task_id).status == "interrupted"
    assert reconciler.get(task.task_id).finished_at is not None
    assert preexisting.read_bytes() == original_history


def test_reconcile_leaves_current_live_other_and_unknown_owners_unchanged(tmp_path: Path) -> None:
    result_dir = tmp_path / "results"
    creator = TaskService(result_dir, owner_probe=lambda owner: False)
    live = creator.create("backtest", {})
    creator.start(live.task_id)

    assert creator.reconcile_interrupted() == []
    assert creator.get(live.task_id).status == "running"

    second_service = TaskService(result_dir, owner_probe=lambda owner: True)
    assert second_service.reconcile_interrupted() == []
    assert second_service.get(live.task_id).status == "running"


def test_reconcile_leaves_unknown_host_unchanged(tmp_path: Path) -> None:
    result_dir = tmp_path / "results"
    creator = TaskService(result_dir)
    unknown = creator.create("signal", {})
    creator.start(unknown.task_id)
    _rewrite_owner(result_dir, unknown.task_id, host="unrecognized-host")

    unknown_probe = TaskService(result_dir, owner_probe=lambda owner: False)
    assert unknown_probe.reconcile_interrupted() == []
    assert unknown_probe.get(unknown.task_id).status == "running"


def test_reconcile_handles_pid_reuse_using_validated_process_identity(tmp_path: Path) -> None:
    result_dir = tmp_path / "results"
    creator = TaskService(result_dir)
    task = creator.create("screen", {})
    creator.start(task.task_id)
    _rewrite_owner(
        result_dir,
        task.task_id,
        host=socket.gethostname(),
        pid=os.getpid(),
        process_identity="different-start-marker-for-reused-pid",
        instance_id="stale-owner",
    )
    probes: list[dict] = []

    def probe(owner: dict) -> bool | None:
        probes.append(dict(owner))
        return owner.get("process_identity") == "current-process-marker"

    reconciler = TaskService(result_dir, owner_probe=probe)
    # The probe establishes that the PID is alive but belongs to a different
    # process identity, so it is safe to treat this saved owner as dead.
    changed = reconciler.reconcile_interrupted()

    assert changed == [task.task_id]
    assert probes and probes[0]["pid"] == os.getpid()
    assert probes[0]["process_identity"] == "different-start-marker-for-reused-pid"
    assert reconciler.get(task.task_id).status == "interrupted"


def test_linux_process_stat_parser_tolerates_non_ascii_command_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_module, "sys", SimpleNamespace(platform="linux"))

    def stat_bytes(start_marker: bytes) -> bytes:
        fields = [b"S"] + [b"1"] * 18 + [start_marker]
        return b"123 (non-ascii-\xff command with ) paren) " + b" ".join(fields)

    raw_stat = stat_bytes(b"456789")
    monkeypatch.setattr(Path, "read_bytes", lambda _path: raw_stat)
    monkeypatch.setattr(Path, "read_text", lambda _path, **_kwargs: raw_stat.decode("ascii"))
    assert service_module._linux_process_identity(123) == "456789"

    raw_stat = stat_bytes(b"\xffbad-marker")
    monkeypatch.setattr(Path, "read_bytes", lambda _path: raw_stat)
    monkeypatch.setattr(Path, "read_text", lambda _path, **_kwargs: raw_stat.decode("ascii"))
    assert service_module._linux_process_identity(123) is None


def test_owner_probe_unknown_liveness_is_conservative(tmp_path: Path) -> None:
    result_dir = tmp_path / "results"
    creator = TaskService(result_dir)
    task = creator.create("signal", {})
    creator.start(task.task_id)
    _rewrite_owner(result_dir, task.task_id, host=socket.gethostname(), instance_id="unverified")

    reconciler = TaskService(result_dir, owner_probe=lambda owner: None)

    assert reconciler.reconcile_interrupted() == []
    assert reconciler.get(task.task_id).status == "running"


def test_other_service_cannot_mutate_live_task_owned_by_first_service(tmp_path: Path) -> None:
    result_dir = tmp_path / "results"
    first = TaskService(result_dir)
    task = first.create("backtest", {})
    second = TaskService(result_dir, owner_probe=lambda owner: True)

    with pytest.raises(TaskOwnershipError):
        second.start(task.task_id)
    assert first.get(task.task_id).status == "queued"


def test_task_routes_use_application_service_and_return_safe_public_records(tmp_path: Path) -> None:
    service = TaskService(tmp_path / "results")
    task = service.create("screen", {"preset_id": "liquid"})
    app = FastAPI()
    app.state.task_service = service
    app.include_router(tasks_router)
    client = TestClient(app)

    listed = client.get("/tasks", params={"kind": "screen", "status": "queued", "limit": 10})
    assert listed.status_code == 200
    assert listed.json() == {"tasks": [task.to_dict()]}
    detail = client.get(f"/tasks/{task.task_id}")
    assert detail.status_code == 200
    assert detail.json() == task.to_dict()
    assert "_owner" not in detail.text
    assert str(tmp_path) not in detail.text


@pytest.mark.parametrize(
    "params",
    [
        {"kind": "unknown"},
        {"status": "active"},
        {"limit": 0},
        {"limit": 501},
    ],
)
def test_task_routes_reject_invalid_filters_with_safe_validation_errors(tmp_path: Path, params: dict) -> None:
    app = FastAPI()
    app.state.task_service = TaskService(tmp_path / "results")
    app.include_router(tasks_router)
    response = TestClient(app).get("/tasks", params=params)
    assert response.status_code in {400, 422}
    assert _SECRET not in response.text
    assert str(tmp_path) not in response.text


def test_task_route_returns_404_for_absent_id_without_echoing_path(tmp_path: Path) -> None:
    app = FastAPI()
    app.state.task_service = TaskService(tmp_path / "results")
    app.include_router(tasks_router)

    response = TestClient(app).get("/tasks/missing-task")

    assert response.status_code == 404
    assert str(tmp_path) not in response.text


def test_create_with_fixed_task_id_is_idempotent_and_legacy_ref_binds_once(tmp_path: Path) -> None:
    service = TaskService(tmp_path / "results")
    task_id = "c4eeb50c0f774c3a9c58f4d72a1ff602"
    snapshot = {"request_fingerprint": "a" * 64, "entry": "unified"}

    queued = service.create(
        "backtest",
        snapshot,
        persist=True,
        task_id=task_id,
        progress_message="排队：等待执行",
    )
    repeated = service.create(
        "backtest",
        snapshot,
        persist=True,
        task_id=task_id,
        progress_message="排队：等待执行",
    )
    assert repeated == queued
    assert queued.progress == {"done": 0, "total": None, "message": "排队：等待执行"}

    with pytest.raises(TaskValidationError):
        service.create("backtest", {"request_fingerprint": "b" * 64}, task_id=task_id)

    running = service.start(task_id)
    reference = {"kind": "backtest", "id": "run-opaque-7"}
    bound = service.bind_legacy_ref(task_id, reference)
    assert bound.status == "running"
    assert bound.legacy_ref == reference

    with pytest.raises(TaskTransitionError):
        service.bind_legacy_ref(task_id, {"kind": "backtest", "id": "different-run"})
    assert service.get(task_id).legacy_ref == reference
    assert running.legacy_ref is None


def test_user_interrupted_task_keeps_schema_one_and_survives_reload(tmp_path: Path) -> None:
    result_dir = tmp_path / "results"
    service = TaskService(result_dir)
    queued = service.create("backtest", {"submission_fingerprint": "c" * 64})
    service.start(queued.task_id)

    interrupted = service.interrupt(
        queued.task_id,
        {"code": "user_cancelled", "message": "用户已停止回测"},
    )
    repeated = service.interrupt(
        queued.task_id,
        {"code": "user_cancelled", "message": "用户已停止回测"},
    )
    loaded = TaskService(result_dir).get(queued.task_id)

    assert repeated == interrupted
    assert loaded.schema_version == 1
    assert loaded.status == "interrupted"
    assert loaded.error == {"code": "user_cancelled", "message": "用户已停止回测"}
    with pytest.raises(TaskTransitionError):
        service.succeed(queued.task_id)
