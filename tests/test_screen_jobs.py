"""选股任务（进度条 + 全量返回）的回归测试。"""

from __future__ import annotations

import time
from threading import Event

import pandas as pd
from fastapi.testclient import TestClient

from app.core.config import PathSettings, Settings
from app.main import create_app
from app.screener.screen import PanelScreener
from app.screener import workflow as workflow_module
from app.screener.jobs import legacy_job_snapshot
from app.tasks.service import TaskService

DATES = [f"202001{day:02d}" for day in range(1, 21)]


class DictLoader:
    def __init__(self, frames):
        self.frames = dict(frames)
        self.codes = sorted(self.frames)

    def __call__(self, code):
        frame = self.frames.get(code)
        return None if frame is None else frame.copy()


def _bars(closes):
    rows = []
    previous = None
    for index, close in enumerate(closes):
        open_price = previous if previous is not None else close
        rows.append(
            {
                "trade_date": DATES[index],
                "open": open_price,
                "high": max(open_price, close),
                "low": min(open_price, close),
                "close": close,
                "volume": 1_000_000.0,
                "amount": close * 1_000_000.0,
            }
        )
        previous = close
    return pd.DataFrame(rows)


def _screener(count=120):
    frames = {
        f"{index:06d}.SZ": _bars([10.0 + 0.1 * index + 0.01 * step for step in range(20)])
        for index in range(1, count + 1)
    }
    return PanelScreener(loader=DictLoader(frames))


def test_screen_limit_none_returns_every_match():
    screener = _screener(120)
    full = screener.screen("20200120", "close", universe="local", order_by="score desc", use_cache=False)
    assert full.count == 120
    assert len(full.rows) == 120

    capped = screener.screen("20200120", "close", universe="local", order_by="score desc", limit=10, use_cache=False)
    assert capped.count == 120
    assert len(capped.rows) == 10


def test_screen_reports_progress():
    screener = _screener(90)
    seen = []
    screener.screen(
        "20200120",
        "close",
        universe="local",
        use_cache=False,
        progress=lambda done, total: seen.append((done, total)),
    )
    assert seen[0][0] == 0
    assert seen[0][1] == 90
    assert seen[-1][0] <= 90
    assert all(total == 90 for _, total in seen)


def _client(tmp_path):
    settings = Settings(
        paths=PathSettings(
            data_dir=tmp_path / "data",
            result_dir=tmp_path / "results",
            log_dir=tmp_path / "logs",
            duckdb_meta_path=tmp_path / "meta.duckdb",
        )
    )
    return TestClient(create_app(settings))


def _wait_for_job(client, job_id):
    snapshot = None
    for _ in range(200):
        response = client.get(f"/screen/jobs/{job_id}")
        assert response.status_code == 200
        snapshot = response.json()
        if snapshot["status"] != "running":
            return snapshot
        time.sleep(0.01)
    return snapshot


def test_legacy_job_is_backed_by_one_persisted_screen_task(tmp_path, monkeypatch):
    app = create_app(
        Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    )
    real_screener = _screener(8)
    progress_reported = Event()
    release_worker = Event()

    class GatedProgressScreener:
        def screen(self, *args, **kwargs):
            report_progress = kwargs.pop("progress")
            report_progress(0, 10)
            report_progress(5, 10)
            progress_reported.set()
            if not release_worker.wait(timeout=10):
                raise TimeoutError("test did not release the screen worker")
            return real_screener.screen(*args, progress=None, **kwargs)

        def local_codes(self):
            return real_screener.local_codes()

    monkeypatch.setattr(workflow_module, "build_screener", lambda _data_dir: GatedProgressScreener())
    client = TestClient(app)

    try:
        response = client.post(
            "/screen/jobs",
            json={"as_of": "20200120", "expression": "close", "universe": "local"},
        )

        assert response.status_code == 200
        job_id = response.json()["job_id"]
        assert progress_reported.wait(timeout=5), "workflow did not report the gated progress callback"
        running_snapshot = client.get(f"/screen/jobs/{job_id}").json()
        assert running_snapshot["status"] == "running"
        assert running_snapshot["done"] == 5
        assert running_snapshot["total"] == 10
        assert running_snapshot["progress"] == 0.5
        assert running_snapshot["elapsed_ms"] >= 0
    finally:
        release_worker.set()

    snapshot = _wait_for_job(client, job_id)
    assert snapshot["status"] == "done"
    assert snapshot["result"]["count"] == 8
    assert {"job_id", "status", "done", "total", "progress", "elapsed_ms", "result"} == set(snapshot)
    records = app.state.task_service.list(kind="screen")
    assert len(records) == 1
    assert records[0].task_id == job_id
    assert records[0].legacy_ref == {"kind": "screen", "id": records[0].input_snapshot["screen_id"]}
    assert records[0].status == "succeeded"

    restarted_tasks = TaskService(app.state.settings.paths.result_dir)
    restarted_snapshot = legacy_job_snapshot(app.state.settings, restarted_tasks, job_id)
    assert restarted_snapshot is not None
    assert restarted_snapshot["status"] == "done"
    assert restarted_snapshot["result"]["count"] == 8


def test_legacy_job_error_is_safe_and_task_backed(tmp_path, monkeypatch):
    app = create_app(
        Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    )
    monkeypatch.setattr(
        workflow_module,
        "build_screener",
        lambda _data_dir: (_ for _ in ()).throw(RuntimeError("Bearer SECRET_SENTINEL")),
    )
    client = TestClient(app)

    response = client.post(
        "/screen/jobs",
        json={"as_of": "20200120", "expression": "close", "universe": "local"},
    )

    snapshot = _wait_for_job(client, response.json()["job_id"])
    assert snapshot["status"] == "error"
    assert snapshot["error"] == "Task failed"
    assert "SECRET_SENTINEL" not in str(snapshot)
    assert app.state.task_service.list(kind="screen")[0].status == "failed"
def test_screen_job_endpoints_validate_and_404():
    client = TestClient(create_app())
    assert client.get("/screen/jobs/not-a-job").status_code == 404
    response = client.post("/screen/jobs", json={"as_of": "20200120", "expression": ""})
    assert response.status_code == 400
    assert "preset" in response.json()["detail"]

def test_legacy_job_reconciles_interrupted_task_as_error_after_restart(tmp_path):
    settings = Settings(paths=PathSettings(result_dir=tmp_path / "results"))
    creator = TaskService(settings.paths.result_dir)
    screen_id = "scr_00000000000000000000000000000001"
    record = creator.create(
        "screen",
        {"mode": "expression", "screen_id": screen_id},
        legacy_ref={"kind": "screen", "id": screen_id},
    )
    creator.start(record.task_id)

    restarted_tasks = TaskService(settings.paths.result_dir, owner_probe=lambda _owner: False)
    assert restarted_tasks.reconcile_interrupted() == [record.task_id]

    snapshot = legacy_job_snapshot(settings, restarted_tasks, record.task_id)
    assert snapshot is not None
    assert snapshot["status"] == "error"
    assert snapshot["error"] == "Task owner is no longer active."
    assert "result" not in snapshot
