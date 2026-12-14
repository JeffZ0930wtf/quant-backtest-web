from __future__ import annotations

import os
import subprocess
from pathlib import Path

import numpy as np

from app.core.config import PathSettings, Settings
from app.data.maintenance import load_maintenance_result
from app.tasks.service import TaskService


def _write_settings(path: Path, data_dir: Path, result_dir: Path) -> None:
    path.write_text(
        "[paths]\n"
        f'data_dir = "{data_dir.as_posix()}"\n'
        f'result_dir = "{result_dir.as_posix()}"\n'
        f'log_dir = "{(result_dir.parent / "logs").as_posix()}"\n',
        encoding="utf-8",
    )


def _amv_fixture(data_dir: Path, *, valid: bool) -> None:
    amv_data = data_dir / "series" / "amv"
    amv_data.mkdir(parents=True)
    if valid:
        (amv_data / "calendar.json").write_text('["2026-01-02"]', encoding="utf-8")
        np.save(amv_data / "amv_partial.npy", np.asarray([100.0]))


def test_scheduler_links_exact_daily_update_child_result(tmp_path, monkeypatch) -> None:
    from app.signals import scheduler

    result_dir = tmp_path / "results"
    success_data = tmp_path / "success" / "data"
    failure_data = tmp_path / "failure" / "data"
    success_data.mkdir(parents=True)
    failure_data.mkdir(parents=True)
    _amv_fixture(success_data, valid=True)
    _amv_fixture(failure_data, valid=False)
    success_config = tmp_path / "success.toml"
    failure_config = tmp_path / "failure.toml"
    _write_settings(success_config, success_data, result_dir)
    _write_settings(failure_config, failure_data, result_dir)

    settings = Settings(paths=PathSettings(data_dir=success_data, result_dir=result_dir))
    monkeypatch.setenv("QUANT_CONFIG_PATH", str(success_config))
    monkeypatch.setenv("QUANT_DATA_DIR", str(success_data))
    real_run = subprocess.run
    fail_before_task_creation = False

    def isolated_child(command, **kwargs):
        args = list(command)
        args.extend(["--skip-bars"])
        if fail_before_task_creation:
            args.extend(["--date", "invalid-date"])
        return real_run(args, **kwargs)

    monkeypatch.setattr(scheduler.subprocess, "run", isolated_child)

    succeeded = scheduler.run_data_update_job(settings)
    assert succeeded["status"] == "ok"
    assert succeeded["task_id"]
    assert succeeded["maintenance_id"]
    success_task = TaskService(result_dir).get(succeeded["task_id"])
    assert success_task.kind == "data_update"
    assert success_task.status == "succeeded"
    assert success_task.legacy_ref == {
        "kind": "data_update",
        "id": succeeded["maintenance_id"],
    }
    assert success_task.result_ref == success_task.legacy_ref
    success_record = load_maintenance_result(settings, succeeded["maintenance_id"])
    assert success_record is not None
    assert success_record.task_id == succeeded["task_id"]
    assert success_record.workflow == "daily_update"
    assert success_record.status == "success"

    monkeypatch.setenv("QUANT_CONFIG_PATH", str(failure_config))
    monkeypatch.setenv("QUANT_DATA_DIR", str(failure_data))
    failed = scheduler.run_data_update_job(settings)
    assert failed["status"] == "failed"
    assert failed["task_id"]
    assert failed["maintenance_id"]
    failed_task = TaskService(result_dir).get(failed["task_id"])
    assert failed_task.kind == "data_update"
    assert failed_task.status == "failed"
    assert failed_task.legacy_ref == {
        "kind": "data_update",
        "id": failed["maintenance_id"],
    }
    failed_record = load_maintenance_result(settings, failed["maintenance_id"])
    assert failed_record is not None
    assert failed_record.task_id == failed["task_id"]
    assert failed_record.workflow == "daily_update"
    assert failed_record.status == "failed"

    fail_before_task_creation = True
    failed_before_init = scheduler.run_data_update_job(settings)
    assert failed_before_init["status"] == "failed"
    assert "task_id" not in failed_before_init
    assert "maintenance_id" not in failed_before_init
    assert len(TaskService(result_dir).list(kind="data_update")) == 2
