from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from app.core.config import PathSettings, Settings
from app.data.maintenance import (
    MaintenanceRequest,
    create_maintenance_task,
    load_maintenance_result,
    read_maintenance_operation,
    run_maintenance,
)
from app.data.storage.parquet_store import MarketDataStore
from app.tasks.service import TaskService


def _settings(tmp_path: Path) -> Settings:
    return Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))


def _request() -> MaintenanceRequest:
    return MaintenanceRequest(kind="daily", workflow="daily_basic_date", options={"trade_date": "20260102"})


class ExactDateProvider:
    def fetch_daily_basic_by_trade_date(self, *, trade_date: str) -> pd.DataFrame:
        return pd.DataFrame([{"ts_code": "000001.SZ", "trade_date": trade_date, "total_mv": 1.25}])


def _queued(settings: Settings, service: TaskService):
    return create_maintenance_task(settings, _request(), service=service)


def _assert_failed_and_readable(settings: Settings, handle) -> None:
    task = handle.context.service.get(handle.context.task_id)
    assert task.status == "failed"
    result = load_maintenance_result(settings, handle.context.maintenance_id)
    assert result is not None
    assert result.status in {"failed", "partial"}
    operation = read_maintenance_operation(settings, handle.context.maintenance_id)
    assert operation is not None
    assert operation["status"] == result.status
    stored = (settings.paths.result_dir / "data_updates" / f"{handle.context.maintenance_id}.json").read_text(
        encoding="utf-8"
    )
    assert json.loads(stored)["status"] == result.status


def test_running_operation_index_failure_terminalizes_task_and_result(tmp_path, monkeypatch) -> None:
    import app.data.maintenance as maintenance

    settings = _settings(tmp_path)
    service = TaskService(settings.paths.result_dir)
    handle = _queued(settings, service)
    original = maintenance.write_maintenance_operation

    def fail_running(settings, maintenance_id, task_id, status):
        if status == "running":
            raise OSError("index write unavailable")
        return original(settings, maintenance_id, task_id, status)

    monkeypatch.setattr(maintenance, "write_maintenance_operation", fail_running)

    result = run_maintenance(
        settings,
        _request(),
        task=handle.context,
        provider=ExactDateProvider(),
        store=MarketDataStore(settings.paths.data_dir),
    )

    assert result.status == "failed"
    _assert_failed_and_readable(settings, handle)


def test_provider_construction_failure_terminalizes_task_and_result(tmp_path, monkeypatch) -> None:
    import app.data.maintenance as maintenance

    settings = _settings(tmp_path)
    service = TaskService(settings.paths.result_dir)
    handle = _queued(settings, service)

    def fail_provider(_token):
        raise RuntimeError("token=provider-construction-sentinel")

    monkeypatch.setattr(maintenance, "TushareProvider", fail_provider)
    result = run_maintenance(
        settings,
        _request(),
        task=handle.context,
        store=MarketDataStore(settings.paths.data_dir),
    )

    assert result.status == "failed"
    _assert_failed_and_readable(settings, handle)
    assert "provider-construction-sentinel" not in json.dumps(result.to_dict())


def test_progress_persistence_failure_terminalizes_task_and_result(tmp_path) -> None:
    class ProgressFailureTaskService(TaskService):
        def progress(self, task_id: str, done: int, total: int | None = None, message: str = ""):
            raise OSError("progress storage unavailable")

    settings = _settings(tmp_path)
    service = ProgressFailureTaskService(settings.paths.result_dir)
    handle = _queued(settings, service)

    result = run_maintenance(
        settings,
        _request(),
        task=handle.context,
        provider=ExactDateProvider(),
        store=MarketDataStore(settings.paths.data_dir),
    )

    assert result.status != "success"
    _assert_failed_and_readable(settings, handle)


def test_success_task_persistence_failure_is_downgraded_and_terminalized(tmp_path) -> None:
    class SucceedFailureTaskService(TaskService):
        def succeed(self, task_id: str, *, result_ref=None, summary=None):
            raise OSError("success storage unavailable")

    settings = _settings(tmp_path)
    service = SucceedFailureTaskService(settings.paths.result_dir)
    handle = _queued(settings, service)

    result = run_maintenance(
        settings,
        _request(),
        task=handle.context,
        provider=ExactDateProvider(),
        store=MarketDataStore(settings.paths.data_dir),
    )

    assert result.status == "failed"
    assert result.counts["completed"] == 1
    assert result.counts["success"] == 1
    assert result.counts["failed"] == 0
    assert result.counts["success"] + result.counts["skipped"] + result.counts["failed"] == result.counts["completed"]
    _assert_failed_and_readable(settings, handle)


@pytest.mark.parametrize("script_name", ["sync_all_a.py", "sync_daily_basic.py", "daily_update.py"])
def test_ingestion_script_defaults_resolve_from_project_root_when_cwd_differs(tmp_path, monkeypatch, script_name) -> None:
    import importlib.util
    from types import SimpleNamespace

    from app.core.config import PathSettings, Settings

    project_root = tmp_path / "project"
    invocation_dir = tmp_path / "unrelated-cwd"
    invocation_dir.mkdir()
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "ingestion" / script_name
    spec = importlib.util.spec_from_file_location(f"review_{script_name.replace('.', '_')}", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.ROOT = project_root
    settings = Settings(paths=PathSettings(data_dir=Path("configured-data"), result_dir=Path("configured-results")))
    monkeypatch.setattr(module, "get_settings", lambda: settings)
    captured = {}

    def fake_run(active_settings, request, *, store):
        captured.update(settings=active_settings, request=request, store=store)
        payload = {"stocks": [], "index": [], "etf": []} if script_name == "daily_update.py" else {
            "ok": 0, "empty": 0, "failed": 0, "rows": 0, "elapsed_sec": 0,
            "failures": [], "failure_file": None,
        }
        return SimpleNamespace(status="success", errors=[], legacy_payload=payload)

    monkeypatch.setattr(module, "run_maintenance", fake_run)
    monkeypatch.chdir(invocation_dir)

    assert module.main([]) == 0
    assert captured["store"].base_dir == (project_root / "configured-data").resolve()
    assert captured["settings"].paths.data_dir == (project_root / "configured-data").resolve()
    assert captured["settings"].paths.result_dir == Path("configured-results")
    assert captured["settings"] is not settings


@pytest.mark.parametrize("script_name", ["sync_all_a.py", "sync_daily_basic.py"])
@pytest.mark.parametrize("override_kind", ["relative", "absolute"])
def test_history_script_data_dir_override_keeps_cli_path_semantics(tmp_path, monkeypatch, script_name, override_kind) -> None:
    import importlib.util
    from types import SimpleNamespace

    from app.core.config import PathSettings, Settings

    project_root = tmp_path / "project"
    invocation_dir = tmp_path / "unrelated-cwd"
    invocation_dir.mkdir()
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "ingestion" / script_name
    spec = importlib.util.spec_from_file_location(f"override_{script_name.replace('.', '_')}_{override_kind}", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.ROOT = project_root
    settings = Settings(paths=PathSettings(data_dir=Path("configured-data"), result_dir=Path("configured-results")))
    monkeypatch.setattr(module, "get_settings", lambda: settings)
    captured = {}

    def fake_run(active_settings, request, *, store):
        captured.update(settings=active_settings, request=request, store=store)
        return SimpleNamespace(
            status="success", errors=[],
            legacy_payload={"ok": 0, "empty": 0, "failed": 0, "rows": 0, "elapsed_sec": 0, "failures": [], "failure_file": None},
        )

    monkeypatch.setattr(module, "run_maintenance", fake_run)
    monkeypatch.chdir(invocation_dir)
    supplied = invocation_dir / "absolute-data" if override_kind == "absolute" else Path("alternate-data")

    assert module.main(["--data-dir", str(supplied), "--codes", "000001.SZ"]) == 0
    expected = supplied.resolve() if override_kind == "absolute" else (invocation_dir / supplied).resolve()
    assert captured["store"].base_dir == expected
    assert captured["settings"].paths.data_dir == expected


def test_daily_update_resolves_relative_result_and_amv_roots_from_project(tmp_path, monkeypatch) -> None:
    import app.core.config as config
    import app.data.maintenance_adapters as adapters
    from app.data.maintenance import MaintenanceRequest, run_maintenance

    project_root = tmp_path / "project"
    project_root.mkdir()
    monkeypatch.setattr(config, "PROJECT_ROOT", project_root)
    settings = Settings(paths=PathSettings(data_dir=Path("relative-data"), result_dir=Path("relative-results")))
    store = MarketDataStore(project_root / "relative-data")
    monkeypatch.setattr(adapters, "_missing_days", lambda *_args: [])
    seen_amv_dirs = []

    def update_amv(_store, amv_dir):
        seen_amv_dirs.append(amv_dir)
        amv_dir.mkdir(parents=True, exist_ok=True)
        (amv_dir / "fixture.marker").write_text("updated", encoding="utf-8")
        return {"status": "fixture"}

    monkeypatch.setattr(adapters, "_update_amv", update_amv)
    monkeypatch.chdir(tmp_path)

    result = run_maintenance(
        settings,
        MaintenanceRequest(kind="daily", workflow="daily_update", options={"skip_bars": True}),
        provider=object(),
        store=store,
    )

    assert result.status == "success"
    assert seen_amv_dirs == [project_root / "relative-data" / "series" / "amv"]
    assert (project_root / "relative-results" / "last_update.json").is_file()
    assert (project_root / "relative-data" / "series" / "amv" / "fixture.marker").read_text(encoding="utf-8") == "updated"
    assert not (tmp_path / "relative-results" / "last_update.json").exists()


def test_daily_update_prerequisite_failure_keeps_commits_but_skips_amv_and_last_update(tmp_path, monkeypatch) -> None:
    import app.data.maintenance_adapters as adapters
    from app.data.inventory import scan_inventory

    settings = _settings(tmp_path)
    store = MarketDataStore(settings.paths.data_dir)
    result_dir = settings.paths.result_dir
    result_dir.mkdir(parents=True)
    last_update = result_dir / "last_update.json"
    previous_last_update = b'{"previous": true}\n'
    last_update.write_bytes(previous_last_update)
    amv_dir = store.base_dir / "series" / "amv"
    amv_dir.mkdir(parents=True)
    calendar_path = amv_dir / "calendar.json"
    amv_path = amv_dir / "amv_partial.npy"
    calendar_path.write_bytes(b'["old-day"]\n')
    amv_path.write_bytes(b"old-amv")
    monkeypatch.setattr(adapters, "_missing_days", lambda *_args: ["20260105", "20260106"])

    def write_stocks(_provider, active_store, day):
        active_store.write_daily_bars(
            pd.DataFrame([{
                "ts_code": "600519.SH", "trade_date": day, "open": 10.0, "high": 10.0,
                "low": 10.0, "close": 10.0, "volume": 37.0, "amount": 23.0, "adj_factor": 1.0,
            }]),
            asset_type="stock", code="600519.SH",
        )
        active_store.write_daily_basic(
            pd.DataFrame([{"ts_code": "600519.SH", "trade_date": day, "total_mv": 12.5}]),
            code="600519.SH",
        )
        return {"rows": 1, "basic_rows": 1, "files": 1, "skipped": False}

    def fail_index(*_args):
        raise RuntimeError("provider failed after stock commit")

    def unexpected_later_side_effect(*_args):
        raise AssertionError("dependent stage must not execute")

    monkeypatch.setattr(adapters, "_update_stocks", write_stocks)
    monkeypatch.setattr(adapters, "_update_index", fail_index)
    monkeypatch.setattr(adapters, "_update_etf", unexpected_later_side_effect)
    monkeypatch.setattr(adapters, "_update_amv", unexpected_later_side_effect)

    result = run_maintenance(
        settings,
        MaintenanceRequest(kind="daily", workflow="daily_update", options={"date": "20260105"}),
        provider=object(),
        store=store,
    )

    assert result.status == "partial"
    assert result.counts["unit"] == "trade_date"
    assert result.counts["completed"] == 1 and result.counts["failed"] == 1
    assert result.counts["success"] == 0
    assert result.counts["success"] + result.counts["skipped"] + result.counts["failed"] == result.counts["completed"]
    assert result.stages[0]["success"] == 1
    assert result.stages[1]["success"] == 1
    assert result.stages[2]["failed"] == 1
    assert result.errors[0]["item"] == "index"
    assert result.legacy_payload["days_updated"] == ["20260105"]
    assert len(result.legacy_payload["stocks"]) == 1
    assert "amv" not in result.legacy_payload
    assert last_update.read_bytes() == previous_last_update
    assert calendar_path.read_bytes() == b'["old-day"]\n'
    assert amv_path.read_bytes() == b"old-amv"
    assert store.has_daily_bars("stock", "600519.SH")
    assert any(entry.kind == "daily_basic" for entry in scan_inventory(store.base_dir).entries)
    assert TaskService(settings.paths.result_dir).get(result.task_id).status == "failed"


def test_daily_update_amv_failure_does_not_change_trade_date_count_unit(tmp_path, monkeypatch) -> None:
    import app.data.maintenance_adapters as adapters
    import importlib.util
    from app.data.maintenance import MaintenanceRequest, run_maintenance

    settings = _settings(tmp_path)
    settings.paths.result_dir.mkdir(parents=True)
    last_update = settings.paths.result_dir / "last_update.json"
    prior_bytes = b'{"prior": "kept"}\n'
    last_update.write_bytes(prior_bytes)
    monkeypatch.setattr(adapters, "_missing_days", lambda *_args: [])

    def fail_amv(*_args):
        raise OSError("AMV write failed")

    monkeypatch.setattr(adapters, "_update_amv", fail_amv)
    result = run_maintenance(
        settings,
        MaintenanceRequest(kind="daily", workflow="daily_update", options={"skip_bars": True}),
        provider=object(),
        store=MarketDataStore(settings.paths.data_dir),
    )

    assert result.status == "failed"
    assert result.counts == {
        "unit": "trade_date", "requested": 0, "completed": 0, "success": 0,
        "skipped": 0, "empty": 0, "failed": 0, "rows": 0,
    }
    amv_stage = next(stage for stage in result.stages if stage["name"] == "amv")
    assert amv_stage["unit"] == "stage" and amv_stage["failed"] == 1
    assert TaskService(settings.paths.result_dir).get(result.task_id).status == "failed"
    assert last_update.read_bytes() == prior_bytes
    assert "last_update.json" not in result.outputs
    stored_result = load_maintenance_result(settings, result.maintenance_id)
    assert stored_result is not None and stored_result.status == "failed"

    last_update.unlink()
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "ingestion" / "daily_update.py"
    spec = importlib.util.spec_from_file_location("daily_update_amv_failure_under_test", script_path)
    assert spec is not None and spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    monkeypatch.setattr(script, "get_settings", lambda: settings)
    assert script.main(["--skip-bars"]) == 1
    assert not last_update.exists()
    task = TaskService(settings.paths.result_dir).list(kind="data_update")[0]
    assert task.status == "failed"
    latest_result = load_maintenance_result(settings, task.legacy_ref["id"])
    assert latest_result is not None and latest_result.status == "failed"
    assert "last_update.json" not in latest_result.outputs


def test_daily_update_existing_stock_then_index_failure_counts_one_failed_date(tmp_path, monkeypatch) -> None:
    import app.data.maintenance_adapters as adapters

    settings = _settings(tmp_path)
    store = MarketDataStore(settings.paths.data_dir)
    store.write_daily_bars(
        pd.DataFrame([{
            "ts_code": "600519.SH", "trade_date": "20260105", "open": 10.0,
            "high": 10.0, "low": 10.0, "close": 10.0, "volume": 37.0,
            "amount": 23.0, "adj_factor": 1.0,
        }]),
        asset_type="stock", code="600519.SH",
    )
    monkeypatch.setattr(adapters, "_missing_days", lambda *_args: ["20260105"])

    def fail_index(*_args):
        raise RuntimeError("index failed")

    def unexpected_side_effect(*_args):
        raise AssertionError("later stage must not run")

    monkeypatch.setattr(adapters, "_update_index", fail_index)
    monkeypatch.setattr(adapters, "_update_etf", unexpected_side_effect)
    monkeypatch.setattr(adapters, "_update_amv", unexpected_side_effect)

    result = run_maintenance(
        settings,
        MaintenanceRequest(kind="daily", workflow="daily_update", options={"date": "20260105"}),
        provider=object(),
        store=store,
    )

    assert result.counts == {
        "unit": "trade_date", "requested": 1, "completed": 1, "success": 0,
        "skipped": 0, "empty": 0, "failed": 1, "rows": 0,
    }
    assert result.counts["success"] + result.counts["skipped"] + result.counts["failed"] == result.counts["completed"]
    assert result.stages[0]["skipped"] == 1
    assert result.stages[2]["failed"] == 1
    assert TaskService(settings.paths.result_dir).get(result.task_id).status == "failed"


def test_daily_progress_failures_do_not_add_a_duplicate_date_count(tmp_path, monkeypatch) -> None:
    import app.data.maintenance as maintenance
    import app.data.maintenance_adapters as adapters

    class ProgressFailureTaskService(TaskService):
        def progress(self, task_id: str, done: int, total: int | None = None, message: str = ""):
            if message == "maintenance finished":
                raise OSError("progress persistence unavailable")
            return super().progress(task_id, done, total, message)

    settings = _settings(tmp_path)
    store = MarketDataStore(settings.paths.data_dir)
    monkeypatch.setattr(maintenance, "TaskService", ProgressFailureTaskService)
    monkeypatch.setattr(adapters, "_missing_days", lambda *_args: ["20260105"])

    def write_stocks(_provider, active_store, day):
        active_store.write_daily_bars(
            pd.DataFrame([{
                "ts_code": "600519.SH", "trade_date": day, "open": 10.0, "high": 10.0,
                "low": 10.0, "close": 10.0, "volume": 37.0, "amount": 23.0,
                "adj_factor": 1.0,
            }]),
            asset_type="stock", code="600519.SH",
        )
        active_store.write_daily_basic(
            pd.DataFrame([{"ts_code": "600519.SH", "trade_date": day, "total_mv": 12.5}]),
            code="600519.SH",
        )
        return {"rows": 1, "basic_rows": 1, "files": 1, "skipped": False}

    monkeypatch.setattr(adapters, "_update_stocks", write_stocks)
    monkeypatch.setattr(adapters, "_update_index", lambda *_args: {"codes": 1, "files": 1})
    monkeypatch.setattr(adapters, "_update_etf", lambda *_args: {"codes": 1, "files": 1})
    monkeypatch.setattr(adapters, "_update_amv", lambda *_args: {"status": "up-to-date"})

    result = run_maintenance(
        settings,
        MaintenanceRequest(kind="daily", workflow="daily_update", options={"date": "20260105"}),
        provider=object(),
        store=store,
    )

    assert result.counts["unit"] == "trade_date"
    assert result.counts["completed"] == 1
    assert result.counts["success"] == 1 and result.counts["skipped"] == 0 and result.counts["failed"] == 0
    assert result.counts["success"] + result.counts["skipped"] + result.counts["failed"] == result.counts["completed"]
    assert result.stages[0]["success"] == 1 and result.stages[1]["success"] == 1
    assert result.status == "partial"
    assert TaskService(settings.paths.result_dir).get(result.task_id).status == "failed"


def test_full_market_empty_date_skips_sleep_but_later_nonempty_dates_are_paced(tmp_path, monkeypatch) -> None:
    import app.data.sync.full_market as full_market
    from app.data.sync.full_market import FullMarketDailySyncRequest, FullMarketSyncService

    store = MarketDataStore(tmp_path)
    store.write_trade_calendar(pd.DataFrame([
        {"exchange": "SSE", "cal_date": day, "is_open": 1, "pretrade_date": None}
        for day in ("20260102", "20260105", "20260106")
    ]))

    class EmptyThenDataProvider:
        def __init__(self):
            self.calls = []

        def fetch_daily_by_trade_date(self, *, trade_date):
            self.calls.append(trade_date)
            if trade_date == "20260102":
                return pd.DataFrame()
            return pd.DataFrame([{
                "ts_code": "000001.SZ", "trade_date": trade_date, "open": 10.0,
                "high": 10.0, "low": 10.0, "close": 10.0, "vol": 5.0, "amount": 7.0,
            }])

    provider = EmptyThenDataProvider()
    sleeps = []
    monkeypatch.setattr(full_market.time, "sleep", lambda seconds: sleeps.append(seconds))

    result = FullMarketSyncService(provider=provider, store=store).sync_daily(
        FullMarketDailySyncRequest(
            start_date="20260102", end_date="20260106", sleep_seconds=0.25,
        )
    )

    assert provider.calls == ["20260102", "20260105", "20260106"]
    assert result.empty_count == 1 and result.success_count == 2
    assert sleeps == [0.25]


@pytest.mark.parametrize(("dataset", "refresh_expected"), [("daily", True), ("daily_basic", False)])
def test_full_market_refreshes_b1_only_for_daily_bars(tmp_path, monkeypatch, dataset, refresh_expected) -> None:
    from types import SimpleNamespace

    import app.data.maintenance_adapters as adapters

    calls = []

    class FakeFullMarketSyncService:
        def __init__(self, provider, store, *, progress_callback=None):
            pass

        def sync_daily(self, request):
            return SimpleNamespace(
                errors=[], requested_count=1, success_count=1, skipped_count=0,
                empty_count=0, failed_count=0, row_count=1, sync_id="daily-sync",
            )

        def sync_daily_basic(self, request):
            return SimpleNamespace(
                errors=[], requested_count=1, success_count=1, skipped_count=0,
                empty_count=0, failed_count=0, row_count=1, sync_id="basic-sync",
            )

    monkeypatch.setattr(adapters, "FullMarketSyncService", FakeFullMarketSyncService)
    monkeypatch.setattr(
        adapters,
        "b1_panel_is_current",
        lambda data_dir, *, adjust="qfq": calls.append((data_dir, adjust)) or True,
    )
    monkeypatch.setattr(adapters, "build_b1_panel", lambda *_args, **_kwargs: pytest.fail("current panel must be reused"))
    request = SimpleNamespace(
        options={
            "dataset": dataset,
            "start_date": "20260102",
            "end_date": "20260105",
            "skip_existing": True,
            "coverage_mode": "range",
            "continue_on_error": True,
            "sleep_seconds": 0.0,
        }
    )
    store = MarketDataStore(tmp_path / "data")

    outcome = adapters._full_market(request, object(), store, lambda *_args: None)

    panel_stages = [stage for stage in outcome.stages if stage["name"] == "b1_panel"]
    assert bool(panel_stages) is refresh_expected
    assert calls == ([(store.base_dir, "qfq")] if refresh_expected else [])


def test_scope_exception_keeps_prior_commit_and_stops_before_later_assets(tmp_path) -> None:
    from app.data.inventory import scan_inventory
    from app.data.maintenance import MaintenanceRequest, run_maintenance

    settings = _settings(tmp_path)
    store = MarketDataStore(settings.paths.data_dir)
    scan_inventory(store.base_dir)

    class PartialScopeProvider:
        def __init__(self):
            self.calls = []

        def fetch_stock_daily(self, *, ts_code, start_date=None, end_date=None):
            self.calls.append(ts_code)
            if ts_code == "000002.SZ":
                raise RuntimeError("second asset failed")
            return pd.DataFrame([
                {"ts_code": ts_code, "trade_date": day, "open": 10.0, "high": 10.0,
                 "low": 10.0, "close": 10.0, "volume": 100.0, "amount": 250.0}
                for day in ("20260102", "20260105")
            ])

    provider = PartialScopeProvider()
    result = run_maintenance(
        settings,
        MaintenanceRequest(
            kind="ensure_scope", workflow="ensure_scope",
            scope={
                "assets": [
                    {"asset_type": "stock", "code": "000001.SZ"},
                    {"asset_type": "stock", "code": "000002.SZ"},
                    {"asset_type": "stock", "code": "000003.SZ"},
                ],
                "start_date": "20260102", "end_date": "20260105",
                "frequency": "daily", "adjust": "none",
            },
        ),
        provider=provider,
        store=store,
    )

    assert provider.calls == ["000001.SZ", "000002.SZ"]
    assert store.has_daily_bars("stock", "000001.SZ")
    assert not store.has_daily_bars("stock", "000003.SZ")
    assert result.status == "partial"
    assert result.counts == {
        "unit": "asset", "requested": 3, "completed": 2, "success": 1,
        "skipped": 0, "empty": 0, "failed": 1, "rows": 2,
    }
    assert set(result.legacy_payload) == {"stock:000001.SZ"}
    assert TaskService(settings.paths.result_dir).get(result.task_id).status == "failed"
    snapshot = scan_inventory(store.base_dir)
    assert any(entry.code == "000001.SZ" and entry.kind == "daily" for entry in snapshot.entries)


def test_scope_incomplete_return_keeps_legacy_http_and_cli_projection(tmp_path, monkeypatch) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from click.testing import CliRunner

    import app.api.routes.data as data_route
    import app.cli as cli_module
    from app.api.routes.data import router as data_router
    from app.cli import cli
    from app.tasks.service import TaskService

    class EmptyScopeProvider:
        def fetch_stock_daily(self, *, ts_code, start_date=None, end_date=None):
            return pd.DataFrame()

    settings = _settings(tmp_path)
    app = FastAPI()
    app.state.settings = settings
    app.state.task_service = TaskService(settings.paths.result_dir)
    app.state.data_store = MarketDataStore(settings.paths.data_dir)
    app.state.data_provider = EmptyScopeProvider()
    app.include_router(data_router)
    response = TestClient(app).post(
        "/data/ensure-scope",
        json={
            "assets": [{"asset_type": "stock", "code": "000001.SZ"}],
            "start_date": "20260102", "end_date": "20260105",
            "frequency": "daily", "adjust": "none",
        },
    )
    assert response.status_code == 200
    assert response.json()["stock:000001.SZ"]["after"]["covers_requested_range"] is False

    monkeypatch.setattr(cli_module, "get_settings", lambda: settings)
    monkeypatch.setattr(cli_module, "_provider_and_store", lambda: (EmptyScopeProvider(), MarketDataStore(settings.paths.data_dir)))
    command = CliRunner().invoke(cli, [
        "data", "ensure-scope", "--asset", "stock:000001.SZ",
        "--start-date", "20260102", "--end-date", "20260105",
    ])
    assert command.exit_code == 0
    assert json.loads(command.output)["stock:000001.SZ"]["after"]["covers_requested_range"] is False


def test_history_cli_fatal_errors_exit_nonzero_but_handled_item_errors_keep_zero(tmp_path, monkeypatch) -> None:
    import importlib.util
    from types import SimpleNamespace

    from app.core.config import PathSettings, Settings

    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    for script_name in ("sync_all_a.py", "sync_daily_basic.py"):
        script_path = Path(__file__).resolve().parents[1] / "scripts" / "ingestion" / script_name
        spec = importlib.util.spec_from_file_location(f"fatal_{script_name.replace('.', '_')}", script_path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        monkeypatch.setattr(module, "get_settings", lambda: settings)
        monkeypatch.setattr(module, "ROOT", tmp_path / "project")
        monkeypatch.setattr(module, "MarketDataStore", lambda path: SimpleNamespace(base_dir=Path(path)))
        for fatal_code in ("RuntimeError", "KeyError"):
            monkeypatch.setattr(module, "run_maintenance", lambda *_args, fatal_code=fatal_code, **_kwargs: SimpleNamespace(
                status="failed", errors=[{"code": fatal_code}],
                legacy_payload={"fatal": "maintenance operation failed", "failed": 1, "ok": 0, "empty": 0, "rows": 0, "elapsed_sec": 0.1, "failures": []},
            ))
            assert module.main(["--codes", "000001.SZ", "--rate", "0"]) == 1
        monkeypatch.setattr(module, "run_maintenance", lambda *_args, **_kwargs: SimpleNamespace(
            status="partial", errors=[{"code": "ValueError"}],
            legacy_payload={"ok": 0, "empty": 0, "failed": 1, "rows": 0, "elapsed_sec": 0.1, "failures": ["000001.SZ error: ValueError"], "failure_file": None},
        ))
        assert module.main(["--codes", "000001.SZ", "--rate", "0"]) == 0


def test_shared_maintenance_root_guard_covers_legacy_and_new_http_routes(tmp_path) -> None:
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api.routes.data import router as data_router
    from app.api.routes.data_maintenance import router as maintenance_router

    class BlockingProvider:
        def __init__(self, *, block=False, fail=False):
            self.entered = threading.Event()
            self.release = threading.Event()
            self.block = block
            self.fail = fail

        def fetch_daily_basic_by_trade_date(self, *, trade_date):
            self.entered.set()
            if self.block:
                assert self.release.wait(10)
            if self.fail:
                raise ValueError("fixture provider failure")
            return pd.DataFrame([{"ts_code": "000001.SZ", "trade_date": trade_date, "total_mv": 1.0}])

    class CountingTaskService(TaskService):
        def __init__(self, path):
            super().__init__(path)
            self.created = 0

        def create(self, *args, **kwargs):
            self.created += 1
            return super().create(*args, **kwargs)

    def make_client(root, provider):
        settings = Settings(paths=PathSettings(data_dir=root / "data", result_dir=root / "results"))
        app = FastAPI()
        app.state.settings = settings
        app.state.task_service = CountingTaskService(settings.paths.result_dir)
        app.state.data_store = MarketDataStore(settings.paths.data_dir)
        app.state.data_provider = provider
        app.include_router(data_router)
        app.include_router(maintenance_router)
        return TestClient(app), app

    body = {"kind": "daily", "workflow": "daily_basic_date", "options": {"trade_date": "20260102"}}
    legacy_body = {"trade_date": "20260102"}
    provider = BlockingProvider(block=True)
    client, app = make_client(tmp_path / "legacy-first", provider)
    with ThreadPoolExecutor(max_workers=1) as executor:
        old_request = executor.submit(client.post, "/data/sync/daily-basic-date", json=legacy_body)
        assert provider.entered.wait(5)
        conflict = client.post("/data/maintenance/jobs", json=body)
        assert conflict.status_code == 409
        provider.release.set()
        assert old_request.result(timeout=10).status_code == 200
    assert app.state.task_service.created == 1

    provider = BlockingProvider(block=True)
    client, _app = make_client(tmp_path / "new-first", provider)
    with ThreadPoolExecutor(max_workers=1) as executor:
        new_request = executor.submit(client.post, "/data/maintenance/jobs", json=body)
        assert provider.entered.wait(5)
        conflict = client.post("/data/sync/daily-basic-date", json=legacy_body)
        assert conflict.status_code == 409
        provider.release.set()
        assert new_request.result(timeout=10).status_code == 202

    blocking = BlockingProvider(block=True)
    client, _app = make_client(tmp_path / "root-one", blocking)
    independent, independent_app = make_client(tmp_path / "root-two", BlockingProvider())
    with ThreadPoolExecutor(max_workers=1) as executor:
        first = executor.submit(client.post, "/data/maintenance/jobs", json=body)
        assert blocking.entered.wait(5)
        assert independent.post("/data/maintenance/jobs", json=body).status_code == 202
        assert independent_app.state.task_service.created == 1
        blocking.release.set()
        assert first.result(timeout=10).status_code == 202

    failing = BlockingProvider(fail=True)
    client, app = make_client(tmp_path / "released-after-error", failing)
    assert client.post("/data/sync/daily-basic-date", json=legacy_body).status_code == 400
    app.state.data_provider = BlockingProvider()
    assert client.post("/data/maintenance/jobs", json=body).status_code == 202


def _run_actual_history_cli(tmp_path, monkeypatch, script_name, failure_mode):
    import importlib.util

    import app.data.maintenance as maintenance

    project_root = tmp_path / "project"
    data_dir = project_root / "data"
    result_dir = project_root / "results"
    settings = Settings(paths=PathSettings(data_dir=data_dir, result_dir=result_dir))
    store = MarketDataStore(data_dir)
    universe = store.base_dir / "universe" / "stock_basic.parquet"
    universe.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([{"ts_code": "000001.SZ"}]).to_parquet(universe, index=False)

    class HistoryProvider:
        def query(self, api_name: str, **_params):
            if failure_mode == "item":
                raise ValueError("handled business failure")
            if api_name == "daily":
                return pd.DataFrame([{
                    "ts_code": "000001.SZ", "trade_date": "20260105", "open": 10.0,
                    "high": 11.0, "low": 9.0, "close": 10.5, "pre_close": 10.0,
                    "change": 0.5, "pct_chg": 5.0, "vol": 37.0, "amount": 23.0,
                }])
            if api_name == "adj_factor":
                return pd.DataFrame([{"ts_code": "000001.SZ", "trade_date": "20260105", "adj_factor": 1.25}])
            if api_name == "daily_basic":
                return pd.DataFrame([{
                    "ts_code": "000001.SZ", "trade_date": "20260105", "close": 10.5,
                    "turnover_rate": 1.1, "turnover_rate_f": 1.2, "volume_ratio": 1.3,
                    "pe": 2.0, "pe_ttm": 3.0, "pb": 4.0, "ps": 5.0, "ps_ttm": 6.0,
                    "dv_ratio": 7.0, "dv_ttm": 8.0, "total_share": 9.0, "float_share": 10.0,
                    "free_share": 11.0, "total_mv": 12.0, "circ_mv": 13.0,
                }])
            raise AssertionError(f"unexpected API {api_name}")

    provider = HistoryProvider()
    monkeypatch.setattr(maintenance, "TushareProvider", lambda _token: provider)
    services = []
    if failure_mode in {"succeed", "final_progress"}:
        class InjectedFailureTaskService(TaskService):
            def __init__(self, path):
                super().__init__(path)
                services.append(self)

            def succeed(self, task_id, *, result_ref=None, summary=None):
                if failure_mode == "succeed":
                    raise OSError("terminal persistence unavailable")
                return super().succeed(task_id, result_ref=result_ref, summary=summary)

            def progress(self, task_id, done, total=None, message=""):
                if failure_mode == "final_progress" and message == "maintenance finished":
                    raise OSError("progress persistence unavailable")
                return super().progress(task_id, done, total, message)

        monkeypatch.setattr(maintenance, "TaskService", InjectedFailureTaskService)

    script_path = Path(__file__).resolve().parents[1] / "scripts" / "ingestion" / script_name
    spec = importlib.util.spec_from_file_location(f"actual_{failure_mode}_{script_name.replace('.', '_')}", script_path)
    assert spec is not None and spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    monkeypatch.setattr(script, "ROOT", project_root)
    monkeypatch.setattr(script, "get_settings", lambda: settings)
    exit_code = script.main(["--codes", "000001.SZ", "--rate", "0"])
    return exit_code, settings, store, services


@pytest.mark.parametrize("script_name", ["sync_all_a.py", "sync_daily_basic.py"])
@pytest.mark.parametrize("failure_mode", ["succeed", "final_progress"])
def test_history_scripts_fail_nonzero_after_real_data_when_service_finalization_fails(
    tmp_path, monkeypatch, capsys, script_name, failure_mode,
) -> None:
    exit_code, settings, store, services = _run_actual_history_cli(
        tmp_path, monkeypatch, script_name, failure_mode,
    )

    assert exit_code != 0
    assert services and services[0].list(kind="data_update")[0].status == "failed"
    code = "000001.SZ"
    if script_name == "sync_all_a.py":
        assert store.daily_bars_path("stock", code).is_file()
    else:
        assert store.daily_basic_path(code).is_file()
    result_files = list((settings.paths.result_dir / "data_updates").glob("*.json"))
    assert len(result_files) == 1
    saved = json.loads(result_files[0].read_text(encoding="utf-8"))
    assert saved["status"] in {"failed", "partial"}
    assert saved["legacy_payload"]["fatal"] == "maintenance operation failed"
    assert saved["counts"]["completed"] == 1
    assert saved["counts"]["success"] == 1
    assert saved["counts"]["failed"] == 0
    assert saved["counts"]["success"] + saved["counts"]["skipped"] + saved["counts"]["failed"] == saved["counts"]["completed"]
    output = capsys.readouterr().out
    assert "同步失败：任务中断" in output
    assert "terminal persistence unavailable" not in output
    assert "progress persistence unavailable" not in output


@pytest.mark.parametrize("script_name", ["sync_all_a.py", "sync_daily_basic.py"])
def test_history_scripts_keep_exit_zero_for_real_handled_per_item_errors(
    tmp_path, monkeypatch, capsys, script_name,
) -> None:
    exit_code, settings, store, _services = _run_actual_history_cli(
        tmp_path, monkeypatch, script_name, "item",
    )

    assert exit_code == 0
    assert not store.daily_bars_path("stock", "000001.SZ").exists()
    assert not store.daily_basic_path("000001.SZ").exists()
    result_files = list((settings.paths.result_dir / "data_updates").glob("*.json"))
    assert len(result_files) == 1
    saved = json.loads(result_files[0].read_text(encoding="utf-8"))
    assert saved["status"] == "failed"
    assert "fatal" not in saved["legacy_payload"]
    assert capsys.readouterr().out
