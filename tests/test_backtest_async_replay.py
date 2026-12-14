
from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

import pytest

from app.backtest import adapters
from app.backtest.commands import RunCommand
from app.backtest.execution import BacktestExecutionService
from app.backtest.replay import ReplayService
from app.backtest.runs import BacktestRunStore
from app.api.routes.backtest_execution import router as backtest_execution_router
from app.api.routes.run_history import router as run_history_router
from app.api.routes.tasks import router as tasks_router
from app.core.config import PathSettings, Settings
from app.tasks.service import TaskService


_ENGINE = "app.backtest.engine.BacktestEngine"


def _decision_source(label: str = "Decision source") -> str:
    return f'''from app.backtest.strategy import DecisionStrategy
from app.backtest.data import DataRequirements

class DecisionSource(DecisionStrategy):
    key = "decision-source"
    label = "{label}"
    default_params = {{"threshold": 4}}
    def requirements(self):
        return DataRequirements(assets=("stock:000001.SZ",))
'''


def _settings(result_dir: Path) -> Settings:
    return Settings(paths=PathSettings(
        data_dir=result_dir.parent / "data",
        result_dir=result_dir,
        log_dir=result_dir.parent / "logs",
        duckdb_meta_path=result_dir.parent / "db" / "meta.duckdb",
    ))


def _app(settings: Settings) -> FastAPI:
    app = FastAPI()
    app.state.settings = settings
    app.state.task_service = TaskService(settings.paths.result_dir)
    app.include_router(backtest_execution_router)
    app.include_router(run_history_router)
    app.include_router(tasks_router)
    return app


def test_backtest_api_background_receipt_keeps_sync_response_and_command_compatible(
    tmp_path: Path, monkeypatch
) -> None:
    from app.strategy_runtime import loader

    settings = _settings(tmp_path / "results")
    app = _app(settings)
    source = _decision_source()
    monkeypatch.setattr(loader, "canonical_key", lambda name: name)
    monkeypatch.setattr(loader, "read_source", lambda key: source)

    def successful(context, _payload, *, configuration=None):
        context.begin_backtest("decision-source", {}, request_snapshot=context.request_snapshot)
        return {"ok": True}

    monkeypatch.setattr(adapters, "run_unified", successful)
    client = TestClient(app)

    synchronous = client.post("/backtest/run", json={"strategy": {"name": "decision-source"}})
    assert synchronous.status_code == 200
    assert set(synchronous.json()) == {"backtest_id", "ok"}
    assert synchronous.json()["ok"] is True

    response = client.post(
        "/backtest/run",
        json={
            "strategy": {"name": "decision-source"},
            "background": True,
            "submission_id": "d4eeb50c-0f77-4c3a-9c58-f4d72a1ff602",
        },
    )
    assert response.status_code == 202
    receipt = response.json()
    assert receipt["task_id"] == "d4eeb50c0f774c3a9c58f4d72a1ff602"
    assert receipt["status"] in {"queued", "running", "succeeded"}
    assert set(receipt) <= {"task_id", "status", "backtest_id"}

    task = app.state.task_service.get(receipt["task_id"])
    assert "background" not in json.dumps(task.input_snapshot)
    assert "submission_id" not in json.dumps(task.input_snapshot)
    from app.backtest.execution import _command_fingerprint

    legacy_payload = {
        "strategy": {"name": "decision-source", "source": None, "params": {}, "universe": []},
        "universe": [],
        "start_date": None,
        "end_date": None,
        "initial_cash": 1_000_000.0,
        "adjust": "qfq",
        "execution_policy": None,
        "persist": True,
    }
    assert task.input_snapshot["submission_fingerprint"] == _command_fingerprint(
        RunCommand(entry="unified", payload=legacy_payload)
    )
    service = app.state.backtest_execution_service
    service.shutdown(wait=True)


def test_replay_background_checks_permissions_and_duplicate_before_reloading_source(
    tmp_path: Path, monkeypatch
) -> None:
    import app.backtest.execution as execution_module
    import app.backtest.replay as replay_module
    from app.strategy_runtime import loader

    settings = _settings(tmp_path / "results")
    store = BacktestRunStore(settings.paths.result_dir)
    original_source = _decision_source("Saved source")
    changed_source = _decision_source("Changed source")
    current_source = {"value": changed_source}
    source_hash = hashlib.sha256(original_source.encode("utf-8")).hexdigest()
    from app.backtest.costs import DEFAULT_COST
    from app.backtest.orders import ExecutionPolicy, serialize_execution_policy

    policy = serialize_execution_policy(ExecutionPolicy(cost=DEFAULT_COST))
    scope = {
        "assets": [{"asset_type": "stock", "code": "000001"}],
        "start_date": "20260101",
        "end_date": "20260102",
        "adjust": "qfq",
    }
    snapshot = {
        "engine": {"identity": _ENGINE},
        "strategy": {"key": "decision-source", "params": {}, "source_hash": source_hash},
        "inputs": {"hash": "a" * 64},
        "policy": {"value": policy, "hash": "b" * 64},
        "scope": scope,
        "capital": {"initial_cash": 1_000_000},
    }
    historic = store.create("decision-source", scope, request_snapshot=snapshot)
    historic = store.save_success(historic, {"metrics": {"trade_count": 0}})

    monkeypatch.setattr(replay_module, "canonical_key", lambda key: key)
    reads: list[str] = []

    def read_current(_key):
        reads.append(current_source["value"])
        return current_source["value"]

    monkeypatch.setattr(replay_module, "read_source", read_current)
    entered = threading.Event()
    release = threading.Event()

    def replay_adapter(context, _payload, *, configuration=None):
        context.begin_backtest("decision-source", {}, request_snapshot=context.request_snapshot)
        entered.set()
        assert release.wait(3)
        return {"ok": True}

    monkeypatch.setattr(adapters, "run_unified", replay_adapter)
    app = _app(settings)
    client = TestClient(app)
    submission_id = "e4eeb50c-0f77-4c3a-9c58-f4d72a1ff602"
    request = {
        "background": True,
        "submission_id": submission_id,
        "allow_data_change": True,
        "allow_source_change": False,
    }

    rejected = client.post(f"/backtests/{historic.backtest_id}/replay", json=request)
    assert rejected.status_code == 409, rejected.text
    assert app.state.task_service.list() == []

    request["allow_source_change"] = True
    accepted = client.post(f"/backtests/{historic.backtest_id}/replay", json=request)
    assert accepted.status_code == 202
    receipt = accepted.json()
    assert receipt["task_id"] == "e4eeb50c0f774c3a9c58f4d72a1ff602"
    assert entered.wait(1)
    reads_after_acceptance = list(reads)
    assert reads_after_acceptance == [changed_source, changed_source]

    current_source["value"] = "source would now fail replay preparation"

    duplicate = client.post(f"/backtests/{historic.backtest_id}/replay", json=request)
    assert duplicate.status_code == 202
    assert duplicate.json()["task_id"] == receipt["task_id"]
    assert reads == reads_after_acceptance

    current_source["value"] = changed_source
    queued_replay_request = dict(
        request,
        submission_id="e4eeb50c-0f77-4c3a-9c58-f4d72a1ff603",
    )
    queued_replay = client.post(
        f"/backtests/{historic.backtest_id}/replay",
        json=queued_replay_request,
    )
    assert queued_replay.status_code == 202
    queued_task_id = queued_replay.json()["task_id"]
    assert app.state.task_service.get(queued_task_id).status == "queued"
    stopped_replay = client.post(f"/tasks/{queued_task_id}/cancel")
    assert stopped_replay.status_code == 200
    assert stopped_replay.json()["status"] == "interrupted"
    assert app.state.task_service.get(queued_task_id).error["code"] == "user_cancelled"

    current_source["value"] = "source would now fail replay preparation"
    conflicting = dict(request, allow_source_change=False)
    conflict = client.post(f"/backtests/{historic.backtest_id}/replay", json=conflicting)
    assert conflict.status_code == 409

    release.set()
    deadline = time.monotonic() + 2
    while app.state.task_service.get(receipt["task_id"]).status not in {"succeeded", "failed"} and time.monotonic() < deadline:
        time.sleep(0.01)
    task = app.state.task_service.get(receipt["task_id"])
    assert task.status == "succeeded"
    assert task.legacy_ref == task.result_ref
    rerun = store.get(task.result_ref["id"])
    assert rerun.result == {"ok": True}
    assert rerun.request_snapshot["lineage"]["source_backtest_id"] == historic.backtest_id
    assert rerun.request_snapshot["lineage"]["accepted_changes"] == {"data": True, "source": True}
    app.state.backtest_execution_service.shutdown(wait=True)


def test_progress_reporter_throttles_date_updates_and_flushes_phase_and_final(
    tmp_path: Path, monkeypatch
) -> None:
    import app.backtest.execution as execution_module

    service = TaskService(tmp_path / "results")
    task = service.create("backtest", {})
    service.start(task.task_id)
    clock = iter([0.0, 0.1, 0.2, 1.1, 1.2, 1.3, 1.4])
    monkeypatch.setattr(execution_module.time, "monotonic", lambda: next(clock))
    saved = []
    original_progress = service.progress

    def observed_progress(task_id, done, total=None, message=""):
        saved.append((done, total, message))
        return original_progress(task_id, done, total, message)

    monkeypatch.setattr(service, "progress", observed_progress)
    reporter = execution_module._TaskProgressReporter(service, task.task_id)

    reporter(0, None, "准备：读取参数")
    reporter(0, None, "准备：读取参数 1/2")
    reporter(0, 3, "计算：2026-01-01")
    reporter(1, 3, "计算：2026-01-02")
    reporter(3, 3, "计算：2026-01-03")
    reporter(3, 3, "计算：2026-01-03 策略回调完成")
    reporter(3, 3, "整理：计算结果")

    assert [item[2] for item in saved] == [
        "准备：读取参数",
        "计算：2026-01-01",
        "计算：2026-01-03",
        "整理：计算结果",
    ]


def test_queued_cancel_interrupts_task_without_starting_or_creating_run(tmp_path: Path, monkeypatch) -> None:
    from app.backtest.execution import get_backtest_execution_service
    from app.strategy_runtime import loader

    settings = _settings(tmp_path / "results")
    app = _app(settings)
    client = TestClient(app)
    service = get_backtest_execution_service(app)
    calls = []
    monkeypatch.setattr(service._executor, "submit", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(adapters, "run_unified", lambda *_args, **_kwargs: calls.append("ran"))

    queued = service.submit(
        RunCommand(
            entry="unified",
            payload={"strategy": {"name": "decision-source", "source": _decision_source()}},
        ),
        submission_id="f4eeb50c-0f77-4c3a-9c58-f4d72a1ff602",
    )

    cancelled = client.post(f"/tasks/{queued.task_id}/cancel")
    repeated = client.post(f"/tasks/{queued.task_id}/cancel")

    assert cancelled.status_code == 200
    assert cancelled.json() == {"task_id": queued.task_id, "status": "interrupted"}
    assert repeated.status_code == 200
    record = app.state.task_service.get(queued.task_id)
    assert record.status == "interrupted"
    assert record.error == {"code": "user_cancelled", "message": "用户已停止回测"}
    assert calls == []
    assert BacktestRunStore(settings.paths.result_dir).list() == []
    service.shutdown(wait=True)


def test_running_cancel_waits_for_checkpoint_and_marks_failed_history(
    tmp_path: Path, monkeypatch
) -> None:
    from app.backtest.execution import BacktestExecutionService
    from app.strategy_runtime import loader

    settings = _settings(tmp_path / "results")
    tasks = TaskService(settings.paths.result_dir)
    service = BacktestExecutionService(settings, tasks)
    entered = threading.Event()
    checkpoint = threading.Event()

    def checkpoint_adapter(context, _payload, *, configuration=None):
        context.begin_backtest("decision-source", {}, request_snapshot=context.request_snapshot)
        entered.set()
        assert checkpoint.wait(3)
        context.report_progress(1, 2, "计算：下一个交易日")
        return {"partial": True}

    monkeypatch.setattr(adapters, "run_unified", checkpoint_adapter)
    try:
        queued = service.submit(
            RunCommand(
                entry="unified",
                payload={"strategy": {"name": "decision-source", "source": _decision_source()}},
            ),
            submission_id="a4eeb50c-0f77-4c3a-9c58-f4d72a1ff602",
        )
        assert entered.wait(1)

        stopping = service.cancel(queued.task_id)
        repeated = service.cancel(queued.task_id)
        assert stopping == {"task_id": queued.task_id, "status": "running", "cancel_requested": True}
        assert repeated == stopping
        assert tasks.get(queued.task_id).progress["message"] == "正在停止，等待当前计算步骤结束"

        checkpoint.set()
        deadline = time.monotonic() + 2
        while tasks.get(queued.task_id).status in {"queued", "running"} and time.monotonic() < deadline:
            time.sleep(0.01)

        task = tasks.get(queued.task_id)
        assert task.status == "interrupted"
        assert task.error == {"code": "user_cancelled", "message": "用户已停止回测"}
        assert task.result_ref is None
        run = BacktestRunStore(settings.paths.result_dir).get(task.legacy_ref["id"])
        assert run.status.value == "failed"
        assert run.result is None
        assert run.error["type"] == "user_cancelled"
        assert run.error["message"] == "用户已停止回测"
        assert service.cancel(queued.task_id) == {"task_id": queued.task_id, "status": "interrupted"}
    finally:
        checkpoint.set()
        service.shutdown(wait=True)


def test_cancel_and_success_commit_are_serialized(tmp_path: Path, monkeypatch) -> None:
    from app.backtest.execution import BacktestExecutionService
    from app.backtest.runs import BacktestRunStore as RunStore
    from app.strategy_runtime import loader

    settings = _settings(tmp_path / "results")
    tasks = TaskService(settings.paths.result_dir)
    service = BacktestExecutionService(settings, tasks)
    saving = threading.Event()
    release_save = threading.Event()
    cancel_done = threading.Event()
    cancel_result = []

    def successful(context, _payload, *, configuration=None):
        context.begin_backtest("decision-source", {}, request_snapshot=context.request_snapshot)
        return {"complete": True}

    original_save = RunStore.save_success

    def blocked_save(store, record, result):
        saving.set()
        assert release_save.wait(3)
        return original_save(store, record, result)

    monkeypatch.setattr(adapters, "run_unified", successful)
    monkeypatch.setattr(RunStore, "save_success", blocked_save)
    try:
        task = service.submit(
            RunCommand(
                entry="unified",
                payload={"strategy": {"name": "decision-source", "source": _decision_source()}},
            ),
            submission_id="b4eeb50c-0f77-4c3a-9c58-f4d72a1ff602",
        )
        assert saving.wait(1)

        def cancel():
            cancel_result.append(service.cancel(task.task_id))
            cancel_done.set()

        thread = threading.Thread(target=cancel)
        thread.start()
        release_save.set()
        assert cancel_done.wait(2)
        thread.join(timeout=1)

        assert tasks.get(task.task_id).status == "succeeded"
        assert cancel_result == [{"task_id": task.task_id, "status": "succeeded"}]
        completed = tasks.get(task.task_id)
        record = BacktestRunStore(settings.paths.result_dir).get(completed.result_ref["id"])
        assert record.status.value == "success"
        assert record.result == {"complete": True}
    finally:
        release_save.set()
        service.shutdown(wait=True)


def test_cancel_rejects_non_backtest_and_active_task_without_local_control(tmp_path: Path) -> None:
    from app.backtest.commands import ExecutionError
    from app.backtest.execution import BacktestExecutionService

    settings = _settings(tmp_path / "results")
    tasks = TaskService(settings.paths.result_dir)
    service = BacktestExecutionService(settings, tasks)
    screen = tasks.create("screen", {"preset_id": "liquid"})
    active = tasks.create("backtest", {"submission_fingerprint": "d" * 64})
    tasks.start(active.task_id)

    try:
        with pytest.raises(ExecutionError) as unsupported:
            service.cancel(screen.task_id)
        assert unsupported.value.status_code == 409
        assert unsupported.value.response_body["code"] == "unsupported_task_kind"

        with pytest.raises(ExecutionError) as unavailable:
            service.cancel(active.task_id)
        assert unavailable.value.status_code == 409
        assert unavailable.value.response_body["code"] == "cancellation_unavailable"

        with pytest.raises(ExecutionError) as missing:
            service.cancel("missing-task-id")
        assert missing.value.status_code == 404
    finally:
        service.shutdown(wait=True)
