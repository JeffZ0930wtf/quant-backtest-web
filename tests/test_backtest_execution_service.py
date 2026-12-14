from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.backtest import adapters
from app.backtest.commands import ExecutionError, RunCommand
from app.backtest.execution import BacktestExecutionService
from app.backtest.runs import BacktestRunStatus, BacktestRunStore
from app.core.config import PathSettings, Settings
from app.tasks.service import TaskService


def _service(tmp_path: Path):
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    tasks = TaskService(settings.paths.result_dir)
    return BacktestExecutionService(settings, tasks), tasks, settings


def test_unified_service_persists_result_and_links_succeeded_task(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    service, tasks, settings = _service(tmp_path)
    received: list[dict[str, Any]] = []

    def run(context, payload, *, configuration=None):
        received.append(payload)
        context.begin_backtest("decision-source", {"assets": []})
        return {"strategy_name": "decision-source", "metrics": {"trade_count": 0}}

    monkeypatch.setattr(adapters, "run_unified", run)
    command = RunCommand(entry="unified", payload={"strategy": {"name": "decision-source"}})
    outcome = service.run(command)

    assert outcome.payload == {"strategy_name": "decision-source", "metrics": {"trade_count": 0}}
    assert outcome.task_id and outcome.backtest_id
    assert received == [command.payload]
    task = tasks.get(outcome.task_id)
    assert task.status == "succeeded"
    assert task.legacy_ref == task.result_ref == {"kind": "backtest", "id": outcome.backtest_id}
    record = BacktestRunStore(settings.paths.result_dir).get(outcome.backtest_id)
    assert record.status is BacktestRunStatus.SUCCESS
    assert record.result == outcome.payload
    assert "task_id" not in record.result


def test_persist_false_success_and_error_leave_no_durable_result(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    service, tasks, _settings = _service(tmp_path)

    def success(context, _payload, *, configuration=None):
        context.begin_backtest("ephemeral", {}, request_snapshot=context.request_snapshot)
        return {"ok": True}

    monkeypatch.setattr(adapters, "run_unified", success)
    outcome = service.run(RunCommand(entry="unified", payload={}, persist=False))
    assert outcome.backtest_id is None
    assert outcome.payload == {"ok": True}
    assert tasks.get(outcome.task_id).status == "succeeded"
    assert not (tmp_path / "results").exists()

    def fail_before_boundary(_context, _payload, *, configuration=None):
        raise ValueError("invalid request")

    monkeypatch.setattr(adapters, "run_unified", fail_before_boundary)
    with pytest.raises(ExecutionError) as raised:
        service.run(RunCommand(entry="unified", payload={}, persist=False))
    assert raised.value.status_code == 400
    assert raised.value.backtest_id is None
    assert tasks.get(raised.value.task_id).status == "failed"
    assert not (tmp_path / "results").exists()


def test_failure_before_and_after_result_boundary_keeps_status_truthful(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    service, tasks, settings = _service(tmp_path)

    def fail_before(_context, _payload, *, configuration=None):
        raise ValueError("strategy preflight failed")

    monkeypatch.setattr(adapters, "run_unified", fail_before)
    with pytest.raises(ExecutionError) as preflight:
        service.run(RunCommand(entry="unified", payload={}))
    assert preflight.value.status_code == 400
    assert preflight.value.backtest_id is None
    assert not (tmp_path / "results" / "backtests").exists()

    def fail_after(context, _payload, *, configuration=None):
        context.begin_backtest("decision-source", {"assets": []})
        raise ValueError("engine run failed")

    monkeypatch.setattr(adapters, "run_unified", fail_after)
    with pytest.raises(ExecutionError) as failed_run:
        service.run(RunCommand(entry="unified", payload={}))
    assert failed_run.value.status_code == 400
    assert failed_run.value.backtest_id
    task = tasks.get(failed_run.value.task_id)
    assert task.status == "failed"
    assert task.legacy_ref == {"kind": "backtest", "id": failed_run.value.backtest_id}
    record = BacktestRunStore(settings.paths.result_dir).get(failed_run.value.backtest_id)
    assert record.status is BacktestRunStatus.FAILED


def test_task_success_write_failure_cannot_leave_successful_backtest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    service, tasks, settings = _service(tmp_path)

    def successful_adapter(context, _payload, *, configuration=None):
        context.begin_backtest("decision-source", {}, request_snapshot=context.request_snapshot)
        return {"ok": True}

    monkeypatch.setattr(adapters, "run_unified", successful_adapter)
    original_save = tasks._store.save

    def fail_succeeded_task(record, owner, *, expected_owner_id, create=False):
        if record.status == "succeeded":
            raise OSError("injected task store write failure")
        return original_save(record, owner, expected_owner_id=expected_owner_id, create=create)

    monkeypatch.setattr(tasks._store, "save", fail_succeeded_task)
    with pytest.raises(ExecutionError) as raised:
        service.run(RunCommand(entry="unified", payload={}))
    assert raised.value.status_code == 500
    assert raised.value.backtest_id
    assert tasks.get(raised.value.task_id).status == "failed"
    record = BacktestRunStore(settings.paths.result_dir).get(raised.value.backtest_id)
    assert record.status is BacktestRunStatus.FAILED
    assert record.result is None


def test_result_serialization_failure_fails_run_and_task(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    service, tasks, settings = _service(tmp_path)

    def unserializable(context, _payload, *, configuration=None):
        context.begin_backtest("decision-source", {}, request_snapshot=context.request_snapshot)
        return {"value": object()}

    monkeypatch.setattr(adapters, "run_unified", unserializable)
    with pytest.raises(ExecutionError) as raised:
        service.run(RunCommand(entry="unified", payload={}))
    assert raised.value.status_code == 500
    assert raised.value.backtest_id
    assert tasks.get(raised.value.task_id).status == "failed"
    record = BacktestRunStore(settings.paths.result_dir).get(raised.value.backtest_id)
    assert record.status is BacktestRunStatus.FAILED
    assert record.result is None


def test_background_submission_returns_immediately_is_idempotent_and_reuses_one_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading
    import time

    from app.strategy_runtime import loader

    service, tasks, settings = _service(tmp_path)
    source = '''from app.backtest.strategy import DecisionStrategy
from app.backtest.data import DataRequirements
class DecisionSource(DecisionStrategy):
    key = "decision-source"
    label = "Decision source"
    default_params = {}
    def requirements(self):
        return DataRequirements(assets=("stock:000001.SZ",))
'''
    monkeypatch.setattr(loader, "canonical_key", lambda name: name)
    monkeypatch.setattr(loader, "read_source", lambda key: source)

    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    calls: list[int] = []

    def slow(context, _payload, *, configuration=None):
        calls.append(1)
        context.begin_backtest("decision-source", {}, request_snapshot=context.request_snapshot)
        entered.set()
        assert release.wait(3)
        finished.set()
        return {"ok": True}

    monkeypatch.setattr(adapters, "run_unified", slow)
    command = RunCommand(entry="unified", payload={"strategy": {"name": "decision-source"}})
    submission_id = "c4eeb50c-0f77-4c3a-9c58-f4d72a1ff602"

    try:
        started = time.monotonic()
        first = service.submit(command, submission_id=submission_id)
        elapsed = time.monotonic() - started

        assert elapsed < 1.0
        assert entered.wait(1)
        duplicate = service.submit(command, submission_id=submission_id)
        assert duplicate.task_id == first.task_id
        assert duplicate.input_snapshot == first.input_snapshot
        assert first.task_id == "c4eeb50c0f774c3a9c58f4d72a1ff602"

        with pytest.raises(ExecutionError) as conflict:
            service.submit(
                RunCommand(entry="unified", payload={"strategy": {"name": "different"}}),
                submission_id=submission_id,
            )
        assert conflict.value.status_code == 409

        release.set()
        assert finished.wait(2)
        deadline = time.monotonic() + 2
        while tasks.get(first.task_id).status not in {"succeeded", "failed"} and time.monotonic() < deadline:
            time.sleep(0.01)

        final = tasks.get(first.task_id)
        assert final.status == "succeeded"
        assert calls == [1]
        assert final.legacy_ref == final.result_ref
        assert final.result_ref is not None
        assert len(BacktestRunStore(settings.paths.result_dir).list()) == 1
    finally:
        release.set()
        service.shutdown(wait=True)


def test_queued_strategy_source_is_frozen_and_backtests_run_serially(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading
    import time

    from app.strategy_runtime import loader

    service, tasks, settings = _service(tmp_path)
    def source_version(value: str) -> str:
        return f'''from app.backtest.strategy import DecisionStrategy
from app.backtest.data import DataRequirements
class DecisionSource(DecisionStrategy):
    key = "decision-source"
    label = "{value}"
    default_params = {{"source_version": "{value}"}}
    def requirements(self):
        return DataRequirements(assets=("stock:000001.SZ",))
'''

    first_source = source_version("first inline source")
    source_before_second = source_version("source before second submission")
    current_source = {"value": source_before_second}
    monkeypatch.setattr(loader, "canonical_key", lambda name: name)
    monkeypatch.setattr(loader, "read_source", lambda key: current_source["value"])

    first_entered = threading.Event()
    release_first = threading.Event()
    second_finished = threading.Event()
    sources: list[str] = []
    active = 0
    maximum_active = 0
    state_lock = threading.Lock()

    def controlled(context, payload, *, configuration=None):
        nonlocal active, maximum_active
        with state_lock:
            active += 1
            maximum_active = max(maximum_active, active)
        try:
            source = payload["strategy"]["source"]
            sources.append(source)
            context.begin_backtest("decision-source", {}, request_snapshot=context.request_snapshot)
            if source == first_source:
                first_entered.set()
                assert release_first.wait(3)
            else:
                second_finished.set()
            return {"ok": True}
        finally:
            with state_lock:
                active -= 1

    monkeypatch.setattr(adapters, "run_unified", controlled)
    try:
        first = service.submit(
            RunCommand(
                entry="unified",
                payload={"strategy": {"name": "decision-source", "source": first_source}},
            ),
            submission_id="01010101-0101-4101-8101-010101010101",
        )
        assert first_entered.wait(1)

        second = service.submit(
            RunCommand(entry="unified", payload={"strategy": {"name": "decision-source"}}),
            submission_id="02020202-0202-4202-8202-020202020202",
        )
        assert tasks.get(second.task_id).status == "queued"
        current_source["value"] = source_version("source after second submission")

        release_first.set()
        assert second_finished.wait(2)
        deadline = time.monotonic() + 2
        while tasks.get(second.task_id).status not in {"succeeded", "failed"} and time.monotonic() < deadline:
            time.sleep(0.01)

        assert sources == [first_source, source_before_second]
        assert maximum_active == 1
        assert tasks.get(first.task_id).status == "succeeded"
        assert tasks.get(second.task_id).status == "succeeded"
        assert len(BacktestRunStore(settings.paths.result_dir).list()) == 2
    finally:
        release_first.set()
        service.shutdown(wait=True)


def test_preparation_failure_before_run_boundary_keeps_safe_task_error_and_no_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.strategy_runtime import loader

    service, tasks, settings = _service(tmp_path)
    monkeypatch.setattr(
        loader,
        "validate_source",
        lambda _source: (_ for _ in ()).throw(ValueError("missing required input: close")),
    )
    command = RunCommand(
        entry="unified",
        payload={"strategy": {"name": "decision-source", "source": "invalid"}},
    )

    try:
        with pytest.raises(ExecutionError) as raised:
            service.submit(
                command,
                submission_id="c4eeb50c-0f77-4c3a-9c58-f4d72a1ff603",
            )

        assert raised.value.status_code == 400
        assert raised.value.response_body["task_id"] == raised.value.task_id
        task = tasks.get(raised.value.task_id)
        assert task.status == "failed"
        assert task.error == {"code": "backtest_failed", "message": "missing required input: close"}
        assert not (settings.paths.result_dir / "backtests").exists()
    finally:
        service.shutdown(wait=True)
