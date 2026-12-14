from __future__ import annotations

import json
from datetime import datetime

from app.backtest import runs as runs_module
from app.backtest.runs import BacktestRunRecord, BacktestRunStatus, BacktestRunStore


def test_create_writes_running_record_with_utc_timestamps(tmp_path) -> None:
    store = BacktestRunStore(tmp_path)

    record = store.create("ma5-cross", {"assets": ["stock:000001.SZ"]})

    assert record.status is BacktestRunStatus.RUNNING
    assert record.strategy_name == "ma5-cross"
    assert record.scope == {"assets": ["stock:000001.SZ"]}
    assert record.result is None
    assert record.error is None
    assert record.created_at == record.started_at
    assert record.created_at.endswith("+00:00")
    assert datetime.fromisoformat(record.created_at).utcoffset().total_seconds() == 0
    assert (tmp_path / "backtests" / f"{record.backtest_id}.json").exists()


def test_save_success_persists_result_and_summary_metrics(tmp_path) -> None:
    store = BacktestRunStore(tmp_path)
    record = store.create("ma5-cross", {"assets": ["stock:000001.SZ"]})

    saved = store.save_success(
        record,
        {
            "strategy_name": "ma5-cross",
            "metrics": {"total_return": 0.12, "max_drawdown": 0.03},
        },
    )

    loaded = store.get(record.backtest_id)
    summaries = store.list()

    assert saved.status is BacktestRunStatus.SUCCESS
    assert saved.finished_at is not None
    assert saved.finished_at.endswith("+00:00")
    assert loaded.result == {
        "strategy_name": "ma5-cross",
        "metrics": {"total_return": 0.12, "max_drawdown": 0.03},
    }
    assert summaries[0].backtest_id == record.backtest_id
    assert summaries[0].total_return == 0.12
    assert summaries[0].max_drawdown == 0.03


def test_save_failure_persists_traceback(tmp_path) -> None:
    store = BacktestRunStore(tmp_path)
    record = store.create("ma5-cross", {})

    try:
        raise RuntimeError("indicator failed")
    except RuntimeError as exc:
        saved = store.save_failure(record, exc)

    assert saved.status is BacktestRunStatus.FAILED
    assert saved.error is not None
    assert saved.error["type"] == "RuntimeError"
    assert saved.error["message"] == "indicator failed"
    assert "RuntimeError: indicator failed" in saved.error["traceback"]
    assert store.get(record.backtest_id).error == saved.error


def test_list_ignores_tmp_files_and_handles_missing_metrics(tmp_path) -> None:
    store = BacktestRunStore(tmp_path)
    record = store.create("buy-and-hold", {})
    store.save_success(record, {"metrics": {}})
    (tmp_path / "backtests" / "ignored.tmp").write_text("{not-json", encoding="utf-8")

    summaries = store.list()

    assert len(summaries) == 1
    assert summaries[0].backtest_id == record.backtest_id
    assert summaries[0].total_return is None
    assert summaries[0].max_drawdown is None


def test_list_returns_recent_records_with_limit_and_offset(tmp_path) -> None:
    store = BacktestRunStore(tmp_path)
    for index in range(105):
        record = store.create(f"strategy-{index:03d}", {})
        store.save_success(record, {"metrics": {"total_return": index, "max_drawdown": 0}})

    default_summaries = store.list()
    offset_summaries = store.list(limit=3, offset=2)

    assert len(default_summaries) == 105
    assert default_summaries[0].strategy_name == "strategy-104"
    assert default_summaries[-1].strategy_name == "strategy-000"
    assert [item.strategy_name for item in offset_summaries] == [
        "strategy-102",
        "strategy-101",
        "strategy-100",
    ]


def test_relative_result_dir_resolves_under_project_root(tmp_path) -> None:
    project_root = tmp_path / "project"
    store = BacktestRunStore("results", project_root=project_root)

    record = store.create("ma5-cross", {})

    assert (project_root / "results" / "backtests" / f"{record.backtest_id}.json").exists()


def test_old_backtest_document_without_request_snapshot_remains_readable() -> None:
    old_document = {
        "backtest_id": "old-run",
        "strategy_name": "ma5-cross",
        "scope": {},
        "status": "success",
        "created_at": "2026-12-07T00:00:00+00:00",
        "started_at": "2026-12-07T00:00:00+00:00",
        "finished_at": "2026-12-07T00:01:00+00:00",
        "result": {"metrics": {}},
        "error": None,
    }

    record = BacktestRunRecord.from_dict(old_document)

    assert record.request_snapshot is None
    assert "request_snapshot" not in record.to_dict()


def test_save_success_serialization_failure_records_failed_run(tmp_path) -> None:
    store = BacktestRunStore(tmp_path)
    record = store.create("bad-strategy", {})

    saved = store.save_success(record, {"metrics": {"total_return": object()}})

    assert saved.status is BacktestRunStatus.FAILED
    assert saved.result is None
    assert saved.error is not None
    assert saved.error["type"] == "TypeError"
    assert "not JSON serializable" in saved.error["message"]


def test_writes_use_os_replace(tmp_path, monkeypatch) -> None:
    replaced_paths = []
    real_replace = runs_module.os.replace

    def recording_replace(src, dst):
        replaced_paths.append((src, dst))
        real_replace(src, dst)

    monkeypatch.setattr(runs_module.os, "replace", recording_replace)
    store = BacktestRunStore(tmp_path)

    record = store.create("ma5-cross", {})

    assert replaced_paths
    src, dst = replaced_paths[-1]
    assert str(src).endswith(".tmp")
    assert str(dst).endswith(f"{record.backtest_id}.json")
    assert json.loads((tmp_path / "backtests" / f"{record.backtest_id}.json").read_text())
