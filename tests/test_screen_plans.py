from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.screener.plans as plans_module
import app.screener.workflow as workflow_module
from app.api.routes.expression_screening import router as expression_router
from app.api.routes.screen_plans import router as screen_plans_router
from app.api.routes.tasks import router as tasks_router
from app.screener.jobs import legacy_job_snapshot
from app.core.config import PathSettings, Settings
from app.data.storage.parquet_store import MarketDataStore
from app.screener.plans import ScreenPlanNotFoundError, ScreenPlanStore, ScreenPlanValidationError
from app.screener.screen import PanelScreener
from app.screener.workflow import ScreenWorkflow, load_screen_result
from app.tasks.service import TaskService


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        paths=PathSettings(
            data_dir=tmp_path / "data",
            result_dir=tmp_path / "results",
            log_dir=tmp_path / "logs",
            duckdb_meta_path=tmp_path / "meta.duckdb",
        )
    )


def _expression_request(as_of: str = "20200120") -> dict:
    return {
        "expression": "close",
        "preset": None,
        "as_of": as_of,
        "universe": "local",
        "order_by": "score desc",
        "limit": None,
        "params": None,
        "exclude_st": True,
        "exclude_suspended": True,
        "tradable": True,
        "fields": None,
        "boards": None,
        "exclude_boards": None,
    }


class _DictLoader:
    def __init__(self, frames: dict[str, pd.DataFrame]) -> None:
        self.frames = frames
        self.codes = sorted(frames)

    def __call__(self, code: str) -> pd.DataFrame | None:
        frame = self.frames.get(code)
        return None if frame is None else frame.copy()


def _small_screen() -> PanelScreener:
    dates = ["20200119", "20200120"]
    frames = {
        "000001.SZ": pd.DataFrame(
            {"trade_date": dates, "open": [9.0, 10.0], "high": [10.0, 11.0], "low": [8.0, 9.0], "close": [9.0, 10.0], "volume": [100.0, 110.0], "amount": [900.0, 1100.0]}
        ),
        "600000.SH": pd.DataFrame(
            {"trade_date": dates, "open": [8.0, 12.0], "high": [9.0, 13.0], "low": [7.0, 11.0], "close": [8.0, 12.0], "volume": [100.0, 120.0], "amount": [800.0, 1440.0]}
        ),
    }
    return PanelScreener(loader=_DictLoader(frames))


def _client(settings: Settings) -> tuple[TestClient, TaskService]:
    tasks = TaskService(settings.paths.result_dir)
    app = FastAPI()
    app.state.settings = settings
    app.state.task_service = tasks
    app.include_router(screen_plans_router)
    app.include_router(tasks_router)
    app.include_router(expression_router)
    return TestClient(app), tasks


def test_screen_plan_store_appends_immutable_mode_request_revisions(tmp_path: Path) -> None:
    result_dir = tmp_path / "results"
    store = ScreenPlanStore(result_dir)
    request = _expression_request()

    assert store.list() == []
    assert not (result_dir / "screen_plans").exists()
    first = store.save(name="Momentum", mode="expression", request=request)
    repeated = store.save(name="Momentum", mode="expression", request=request, plan_id=first.plan_id)
    second = store.save(
        name="Momentum",
        mode="expression",
        request={**request, "as_of": "20200119"},
        plan_id=first.plan_id,
    )
    separate = store.save(name="Momentum", mode="expression", request={**request, "as_of": "20200119"})

    assert first.schema_version == 1
    assert first.plan_id.startswith("sp_")
    assert len(first.revision) == 64
    assert repeated.revision == first.revision
    assert repeated.created_at == first.created_at
    assert second.revision != first.revision
    assert separate.plan_id != second.plan_id
    assert separate.revision == second.revision
    assert store.get(first.plan_id).revision == second.revision
    assert [item.revision for item in store.list_versions(first.plan_id)] == [second.revision, first.revision]
    assert store.get(first.plan_id, first.revision).request["as_of"] == "20200120"


def test_screen_plan_store_rejects_invalid_mode_and_unsafe_id_without_writes(tmp_path: Path) -> None:
    result_dir = tmp_path / "results"
    store = ScreenPlanStore(result_dir)

    with pytest.raises(ScreenPlanValidationError):
        store.save(name="bad", mode="other", request={})
    with pytest.raises(ScreenPlanNotFoundError):
        store.get("../outside")

    assert not (result_dir / "screen_plans").exists()


def test_screen_plan_pointer_failure_keeps_previous_revision(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = ScreenPlanStore(tmp_path / "results")
    first = store.save(name="Momentum", mode="expression", request=_expression_request())
    original = plans_module._atomic_write

    def fail_latest(path: Path, content: str) -> None:
        if path.name == "latest.json":
            raise OSError("PRIVATE_PATH_SENTINEL")
        original(path, content)

    monkeypatch.setattr(plans_module, "_atomic_write", fail_latest)
    with pytest.raises(ScreenPlanValidationError):
        store.save(
            name="Momentum",
            mode="expression",
            request={**_expression_request(), "as_of": "20200119"},
            plan_id=first.plan_id,
        )

    assert store.get(first.plan_id).revision == first.revision
    assert [item.revision for item in store.list_versions(first.plan_id)] == [first.revision]
    assert "PRIVATE_PATH_SENTINEL" not in json.dumps([plan.to_dict() for plan in store.list()])


def test_screen_plan_http_run_applies_date_override_without_mutating_saved_revision(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings(tmp_path)
    client, tasks = _client(settings)
    monkeypatch.setattr(workflow_module, "build_screener", lambda _data_dir: _small_screen())
    legacy_result = _small_screen().screen(
        "20200119", "close", universe="local", order_by="score desc", use_cache=False
    )
    assert [(row.code, row.score) for row in legacy_result.rows] == [
        ("000001.SZ", 9.0),
        ("600000.SH", 8.0),
    ]
    created = client.post(
        "/screen/plans",
        json={"name": "Momentum", "mode": "expression", "request": _expression_request()},
    )
    assert created.status_code == 200
    saved = created.json()["plan"]
    plan_id = saved["plan_id"]
    revision = saved["revision"]

    queued = client.post(
        f"/screen/plans/{plan_id}/run",
        json={"revision": revision, "as_of": "20200119"},
    )
    assert queued.status_code == 202
    launch = queued.json()
    assert launch["status"] == "queued"
    assert launch["task_id"] == launch["job_id"]

    task = None
    for _ in range(200):
        task = tasks.get(launch["task_id"])
        if task.status in {"succeeded", "failed", "interrupted"}:
            break
        time.sleep(0.01)
    assert task is not None and task.status == "succeeded"
    result_response = client.get(f"/screen/results/{launch['screen_id']}")
    assert result_response.status_code == 200
    outcome = result_response.json()
    assert outcome["plan_id"] == plan_id
    assert outcome["plan_revision"] == revision
    assert outcome["payload"]["as_of"] == "20200119"
    assert outcome["selection_snapshot"] == {
        "screen_id": launch["screen_id"],
        "plan_id": plan_id,
        "plan_revision": revision,
        "mode": "expression",
        "as_of": "20200119",
        "universe_mode": "fixed",
        "assets": [
            {"asset_type": "stock", "code": "000001.SZ"},
            {"asset_type": "stock", "code": "600000.SH"},
        ],
    }
    assert ScreenPlanStore(settings.paths.result_dir).get(plan_id).request["as_of"] == "20200120"
    assert load_screen_result(settings, launch["screen_id"]) == outcome
    assert len(tasks.list(kind="screen")) == 1


def test_screen_validation_error_does_not_create_task(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    client, tasks = _client(settings)

    response = client.post("/screen/run", json={"as_of": "20200120", "expression": ""})

    assert response.status_code == 400
    assert tasks.list(kind="screen") == []


def test_unexpected_screen_failure_saves_only_safe_terminal_task(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings(tmp_path)
    tasks = TaskService(settings.paths.result_dir)
    monkeypatch.setattr(workflow_module, "build_screener", lambda _data_dir: (_ for _ in ()).throw(RuntimeError("Bearer SECRET_SENTINEL")))
    workflow = ScreenWorkflow(settings, tasks)

    with pytest.raises(RuntimeError):
        workflow.run("expression", _expression_request())

    task = tasks.list(kind="screen")[0]
    assert task.status == "failed"
    assert "SECRET_SENTINEL" not in json.dumps(task.to_dict())
    assert not list((settings.paths.result_dir / "screens").glob("*.json"))

def test_screen_plan_saves_are_serialized_across_store_instances(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    result_dir = tmp_path / "results"
    first_store = ScreenPlanStore(result_dir)
    second_store = ScreenPlanStore(result_dir)
    original_plan = first_store.save(name="Base", mode="expression", request=_expression_request())
    revised_request = {**_expression_request(), "as_of": "20200119"}

    first_revision_entered = threading.Event()
    second_revision_entered = threading.Event()
    release_first_revision = threading.Event()
    first_latest_written = threading.Event()
    original_atomic_write = plans_module._atomic_write
    outcomes: dict[str, object] = {}
    errors: dict[str, BaseException] = {}

    def controlled_atomic_write(path: Path, content: str) -> None:
        thread_name = threading.current_thread().name
        if path.parent.name == "revisions" and thread_name == "screen-plan-a":
            first_revision_entered.set()
            assert release_first_revision.wait(3)
        elif path.parent.name == "revisions" and thread_name == "screen-plan-b":
            second_revision_entered.set()
            release_first_revision.set()
        if path.name == "latest.json" and thread_name == "screen-plan-b":
            assert first_latest_written.wait(3)
            raise OSError("injected latest pointer failure")
        original_atomic_write(path, content)
        if path.name == "latest.json" and thread_name == "screen-plan-a":
            first_latest_written.set()

    monkeypatch.setattr(plans_module, "_atomic_write", controlled_atomic_write)

    def save(store: ScreenPlanStore, key: str, name: str) -> None:
        try:
            outcomes[key] = store.save(
                name=name,
                mode="expression",
                request=revised_request,
                plan_id=original_plan.plan_id,
            )
        except BaseException as exc:
            errors[key] = exc

    thread_a = threading.Thread(target=save, args=(first_store, "a", "Committed name"), name="screen-plan-a")
    thread_b = threading.Thread(target=save, args=(second_store, "b", "Concurrent name"), name="screen-plan-b")
    thread_a.start()
    assert first_revision_entered.wait(3)
    thread_b.start()
    second_revision_entered.wait(0.5)
    release_first_revision.set()
    thread_a.join(3)
    thread_b.join(3)

    assert not thread_a.is_alive()
    assert not thread_b.is_alive()
    assert not second_revision_entered.is_set()
    assert "a" in outcomes
    assert isinstance(errors.get("b"), ScreenPlanValidationError)

    saved = second_store.get(original_plan.plan_id)
    version = second_store.get(original_plan.plan_id, outcomes["a"].revision)
    assert saved.revision == outcomes["a"].revision
    assert version.name == "Committed name"
    assert version.created_at == outcomes["a"].created_at
    versions = second_store.list_versions(original_plan.plan_id)
    assert {item.revision for item in versions} == {original_plan.revision, outcomes["a"].revision}


def test_unknown_explicit_screen_plan_id_returns_404_without_creating_files(tmp_path: Path) -> None:
    result_dir = tmp_path / "results"
    unknown_id = "sp_" + "1" * 32
    store = ScreenPlanStore(result_dir)

    with pytest.raises(ScreenPlanNotFoundError):
        store.save(name="Unknown", mode="expression", request=_expression_request(), plan_id=unknown_id)
    assert not store.root.exists()

    settings = _settings(tmp_path / "http")
    client, _tasks = _client(settings)
    response = client.post(
        "/screen/plans",
        json={
            "name": "Unknown",
            "mode": "expression",
            "request": _expression_request(),
            "plan_id": unknown_id,
        },
    )
    assert response.status_code == 404
    assert not (settings.paths.result_dir / "screen_plans").exists()


@pytest.mark.parametrize("failure_point", ["result_write", "task_succeed"])
def test_screen_workflow_persistence_failure_leaves_no_success_result_or_task(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure_point: str,
) -> None:
    settings = _settings(tmp_path)
    tasks = TaskService(settings.paths.result_dir)
    monkeypatch.setattr(workflow_module, "build_screener", lambda _data_dir: _small_screen())

    if failure_point == "result_write":
        def fail_result_write(_path: Path, _document: dict) -> None:
            raise OSError("injected result persistence failure")

        monkeypatch.setattr(workflow_module, "_write_result", fail_result_write)
    else:
        def fail_task_succeed(_self, *_args, **_kwargs):
            raise OSError("injected task success persistence failure")

        monkeypatch.setattr(TaskService, "succeed", fail_task_succeed)

    with pytest.raises(OSError):
        ScreenWorkflow(settings, tasks).run("expression", _expression_request())

    task = tasks.list(kind="screen")[0]
    assert task.status == "failed"
    assert task.result_ref is None
    assert task.summary is None
    assert not list((settings.paths.result_dir / "screens").glob("*.json"))
    assert load_screen_result(settings, task.input_snapshot["screen_id"]) is None
    legacy_snapshot = legacy_job_snapshot(settings, tasks, task.task_id)
    assert legacy_snapshot is not None
    assert legacy_snapshot["status"] == "error"
    assert "result" not in legacy_snapshot
