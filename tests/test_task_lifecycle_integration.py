from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import PathSettings, Settings
from app.main import create_app
from app.tasks.service import TaskService


def _settings(result_dir: Path) -> Settings:
    return Settings(
        paths=PathSettings(
            data_dir=result_dir.parent / "data",
            result_dir=result_dir,
            log_dir=result_dir.parent / "logs",
            duckdb_meta_path=result_dir.parent / "db" / "meta.duckdb",
        )
    )


def _seed_running_task(result_dir: Path, task_id: str, owner_id: str) -> str:
    service = TaskService(
        result_dir,
        id_factory=lambda: task_id,
        owner_id_factory=lambda: owner_id,
    )
    record = service.create("backtest", {"strategy_id": "fixture"})
    service.start(record.task_id)
    return record.task_id


def test_create_app_exposes_one_task_service_before_lifespan_and_reuses_it(tmp_path: Path) -> None:
    result_dir = tmp_path / "results"
    app = create_app(_settings(result_dir))

    service = app.state.task_service
    assert isinstance(service, TaskService)
    assert service.result_dir == result_dir
    assert not result_dir.exists()

    record = service.create("backtest", {"strategy_id": "fixture"})
    service.start(record.task_id)

    # These callers intentionally do not enter TestClient's lifespan context.
    client = TestClient(app)
    for _ in range(2):
        listed = client.get("/tasks")
        detail = client.get(f"/tasks/{record.task_id}")

        assert listed.status_code == 200
        assert listed.json()["tasks"][0]["task_id"] == record.task_id
        assert listed.json()["tasks"][0]["status"] == "running"
        assert detail.status_code == 200
        assert detail.json()["status"] == "running"
        assert "_owner" not in detail.text
        assert str(result_dir) not in detail.text
        assert app.state.task_service is service
        assert service.get(record.task_id).status == "running"


def test_create_app_instances_have_independent_services_and_result_roots(tmp_path: Path) -> None:
    first_result_dir = tmp_path / "first" / "results"
    second_result_dir = tmp_path / "second" / "results"
    first = create_app(_settings(first_result_dir))
    second = create_app(_settings(second_result_dir))

    assert first.state.task_service is not second.state.task_service
    assert first.state.task_service.result_dir == first_result_dir
    assert second.state.task_service.result_dir == second_result_dir
    assert not first_result_dir.exists()
    assert not second_result_dir.exists()

    first_record = first.state.task_service.create("screen", {"preset_id": "fixture"})
    first_client = TestClient(first)
    second_client = TestClient(second)

    assert first_client.get("/tasks").json()["tasks"][0]["task_id"] == first_record.task_id
    assert second_client.get("/tasks").json() == {"tasks": []}
    assert not second_result_dir.exists()


def test_lifespan_reconciles_only_dead_prior_tasks_before_scheduler_start(
    tmp_path: Path, monkeypatch
) -> None:
    import app.main as main_module

    result_dir = tmp_path / "results"
    dead_id = _seed_running_task(result_dir, "1" * 32, "dead-owner")
    live_id = _seed_running_task(result_dir, "2" * 32, "live-owner")
    unknown_id = _seed_running_task(result_dir, "3" * 32, "unknown-owner")

    historic = result_dir / "backtests" / "historic.json"
    historic.parent.mkdir(parents=True)
    historic.write_bytes(b'{"status":"legacy-running","keep":"byte-for-byte"}')
    historic_bytes = historic.read_bytes()

    settings = _settings(result_dir)
    probe_results = {"dead-owner": False, "live-owner": True}
    events: list[object] = []
    created_services: list[TaskService] = []
    scheduler_token = object()

    def service_factory(path: Path) -> TaskService:
        service = TaskService(
            path,
            owner_probe=lambda owner: probe_results.get(str(owner.get("instance_id"))),
        )
        created_services.append(service)
        return service

    original_reconcile = TaskService.reconcile_interrupted

    def observed_reconcile(service: TaskService) -> list[str]:
        events.append("reconcile")
        return original_reconcile(service)

    def start_scheduler(received_settings: Settings) -> object:
        events.append(("start", received_settings))
        return scheduler_token

    def stop_scheduler(received_scheduler: object) -> None:
        events.append(("stop", received_scheduler))

    monkeypatch.setattr(main_module, "TaskService", service_factory, raising=False)
    monkeypatch.setattr(TaskService, "reconcile_interrupted", observed_reconcile)
    monkeypatch.setattr(main_module, "start_scheduler", start_scheduler)
    monkeypatch.setattr(main_module, "stop_scheduler", stop_scheduler)

    app = create_app(settings)

    assert len(created_services) == 1
    assert app.state.task_service is created_services[0]
    assert events == []

    with TestClient(app) as client:
        assert events == ["reconcile", ("start", settings)]
        response = client.get("/tasks")
        assert response.status_code == 200
        by_id = {item["task_id"]: item for item in response.json()["tasks"]}
        assert by_id[dead_id]["status"] == "interrupted"
        assert by_id[live_id]["status"] == "running"
        assert by_id[unknown_id]["status"] == "running"
        assert client.get(f"/tasks/{dead_id}").json()["status"] == "interrupted"
        assert client.get(f"/tasks/{live_id}").json()["status"] == "running"
        assert client.get(f"/tasks/{unknown_id}").json()["status"] == "running"

    assert events[-1] == ("stop", scheduler_token)
    assert historic.read_bytes() == historic_bytes

def test_scheduler_job_is_data_only(monkeypatch) -> None:
    from app.signals import scheduler as scheduler_module

    settings = Settings()
    scheduler = scheduler_module.build_scheduler(settings)
    jobs = scheduler.get_jobs()

    assert [job.id for job in jobs] == ["daily-data-update"]
    assert jobs[0].func is scheduler_module.run_data_update_job
    assert jobs[0].kwargs == {"settings": settings}


def test_queued_background_task_is_interrupted_after_restart_without_resubmission(
    tmp_path: Path, monkeypatch
) -> None:
    from app.backtest.commands import RunCommand
    from app.backtest.execution import BacktestExecutionService

    result_dir = tmp_path / "results"
    settings = _settings(result_dir)
    tasks = TaskService(result_dir)
    execution = BacktestExecutionService(settings, tasks)
    monkeypatch.setattr(execution._executor, "submit", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(execution, "_freeze_command", lambda command: command)

    queued = execution.submit(
        RunCommand(entry="unified", payload={"strategy": {"name": "frozen"}}),
        submission_id="03030303-0303-4303-8303-030303030303",
    )
    assert tasks.get(queued.task_id).status == "queued"

    restarted = TaskService(result_dir, owner_probe=lambda _owner: False)
    changed = restarted.reconcile_interrupted()

    assert changed == [queued.task_id]
    assert restarted.get(queued.task_id).status == "interrupted"
    assert restarted.get(queued.task_id).result_ref is None
    execution.shutdown(wait=False)


def test_create_app_owns_one_backtest_executor_per_instance_and_closes_it(tmp_path: Path) -> None:
    from app.backtest.execution import BacktestExecutionService

    first = create_app(_settings(tmp_path / "first" / "results"))
    second = create_app(_settings(tmp_path / "second" / "results"))

    assert isinstance(first.state.backtest_execution_service, BacktestExecutionService)
    assert isinstance(second.state.backtest_execution_service, BacktestExecutionService)
    assert first.state.backtest_execution_service is not second.state.backtest_execution_service

    with TestClient(first):
        pass

    assert first.state.backtest_execution_service._closed is True
    second.state.backtest_execution_service.shutdown(wait=True)
