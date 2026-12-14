from __future__ import annotations

import hashlib
from copy import deepcopy

import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes.backtest_execution import router as backtest_execution_router
from app.backtest import adapters
from app.backtest.commands import RunCommand
from app.backtest.engine import BacktestEngine
from app.backtest.execution import BacktestExecutionService
from app.backtest.orders import serialize_execution_policy
from app.backtest.runs import BacktestRunStore
from app.core.config import PathSettings, Settings
from app.strategy_runtime import loader
from app.tasks.service import TaskService


SOURCE = '''from app.backtest.strategy import DecisionStrategy
from app.backtest.data import DataRequirements
from app.backtest.orders import BookSpec

class TestSettingsStrategy(DecisionStrategy):
    key = "test-settings"
    label = "设置测试策略"
    default_params = {"threshold": 4}

    def requirements(self):
        return DataRequirements(assets=("stock:600000.SH",))

    def books(self):
        return (BookSpec(book_id="strategy-book", weight=0.75),)
'''


def _client(tmp_path, monkeypatch):
    from app.backtest import environment

    monkeypatch.setattr(
        environment,
        "environment_config_path",
        lambda _settings: tmp_path / "config" / "engine_environment.json",
    )
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    app = FastAPI()
    app.state.settings = settings
    app.state.task_service = TaskService(settings.paths.result_dir)
    app.include_router(backtest_execution_router)
    return TestClient(app), settings


def _base_request() -> dict:
    return {
        "strategy": {"name": "test-settings", "source": SOURCE, "params": {"threshold": 0}},
        "universe": ["stock:000001.SZ"],
        "start_date": "20240102",
        "end_date": "20240131",
        "initial_cash": 250000,
        "adjust": "hfq",
    }


def test_prepare_returns_canonical_settings_without_creating_run_or_loading_market_data(
    tmp_path, monkeypatch
) -> None:
    client, settings = _client(tmp_path, monkeypatch)

    def unexpected_market_load(*_args, **_kwargs):
        raise AssertionError("prepare must not load market data")

    monkeypatch.setattr(adapters, "prepare_engine_data", unexpected_market_load)

    response = client.post("/backtest/prepare", json=_base_request())

    assert response.status_code == 200
    body = response.json()
    assert body["request"] == {
        "strategy": {
            "key": "test-settings",
            "name": "test-settings",
            "params": {"threshold": 0},
        },
        "universe": ["stock:600000.SH"],
        "start_date": "20240102",
        "end_date": "20240131",
        "initial_cash": 250000.0,
        "adjust": "hfq",
        "execution_policy": body["execution_policy"],
    }
    assert body["strategy"] == {
        "key": "test-settings",
        "label": "设置测试策略",
        "source_hash": hashlib.sha256(SOURCE.encode()).hexdigest(),
    }
    assert body["requirements"] == {"universe": "explicit", "assets": ["stock:600000.SH"]}
    assert body["execution_policy"]["cost"]["commission_bps"] == 0.8
    assert body["execution_policy"]["cost"]["fixed_fee"] == 5
    assert body["execution_policy"]["cost"]["min_commission"] == 0
    assert body["execution_policy"]["settlement"] == "T1"
    assert body["execution_policy"]["books"] == [{"book_id": "strategy-book", "weight": 0.75}]
    assert not settings.paths.result_dir.exists()


def test_prepare_applies_falsy_engine_overrides_and_rejects_policy_mutations(tmp_path, monkeypatch) -> None:
    client, _settings = _client(tmp_path, monkeypatch)
    request = _base_request()
    request["engine_overrides"] = {
        "cost": {
            "commission_bps": 0,
            "fixed_fee": 0,
            "min_commission": 0,
            "stamp_duty_bps": 0,
            "lot_size": 100,
            "allow_fractional": False,
        },
        "fee_schedule": [],
        "insufficient_cash": "reject",
        "settlement": "T1",
        "missing_bar": "reject",
        "zero_volume": "ignore",
        "missing_volume": "block",
        "terminal": "liquidate",
    }

    response = client.post("/backtest/prepare", json=request)

    assert response.status_code == 200
    policy = response.json()["execution_policy"]
    assert policy["cost"] == {
        "commission_bps": 0,
        "fixed_fee": 0,
        "min_commission": 0,
        "stamp_duty_bps": 0,
        "slippage_bps": 0.0,
        "lot_size": 100,
        "allow_fractional": False,
    }
    assert policy["fee_schedule"] == []
    assert policy["books"] == [{"book_id": "strategy-book", "weight": 0.75}]
    assert policy["insufficient_cash"] == "reject"
    assert policy["settlement"] == "T1"
    assert policy["missing_bar"] == "reject"
    assert policy["zero_volume"] == "ignore"
    assert policy["missing_volume"] == "block"
    assert policy["terminal"] == "liquidate"

    for forbidden in (
        {"books": []},
        {"slippage_bps": 0},
        {"cost": {"slippage_bps": 0}},
        {"cost": {"lot_size": 2.5}},
        {"cost": {"allow_fractional": "false"}},
        {"assumptions": {}},
        {"schema_version": 2},
        {"cost": {"commission_bps": 0}, "unknown": True},
    ):
        invalid = {**_base_request(), "engine_overrides": forbidden}
        assert client.post("/backtest/prepare", json=invalid).status_code == 400

    conflicting = _base_request()
    conflicting["engine_overrides"] = {}
    conflicting["execution_policy"] = response.json()["execution_policy"]
    assert client.post("/backtest/prepare", json=conflicting).status_code == 422


def test_legacy_fee_params_migrate_only_with_a_complete_saved_policy(tmp_path, monkeypatch) -> None:
    from app.backtest.costs import TradeCost
    from app.backtest.orders import BookSpec, ExecutionPolicy

    client, _settings = _client(tmp_path, monkeypatch)
    source = '''from app.backtest.strategy import DecisionStrategy
from app.backtest.data import DataRequirements
from app.backtest.orders import BookSpec

class HistoricalB1(DecisionStrategy):
    key = "b1-gate-v5"
    label = "B1 history"
    default_params = {"threshold": 4}
    def requirements(self):
        return DataRequirements()
    def books(self):
        return (BookSpec("main", 1.0),)
'''
    request = {
        "strategy": {
            "name": "b1-gate-v5",
            "source": source,
            "params": {"threshold": 0, "cost_bps": 2.2, "cost_model": "real"},
        },
        "universe": ["stock:600000.SH"],
        "start_date": "20240102",
        "end_date": "20240131",
    }

    rejected = client.post("/backtest/prepare", json=request)
    assert rejected.status_code == 400
    assert "complete execution_policy" in rejected.json()["detail"]

    policy = ExecutionPolicy(
        cost=TradeCost(
            commission_bps=0.8,
            fixed_fee=0,
            min_commission=2,
            stamp_duty_bps=5,
            lot_size=100,
        ),
        books=(BookSpec("main", 1.0),),
    )
    migrated = client.post(
        "/backtest/prepare",
        json={**request, "execution_policy": serialize_execution_policy(policy)},
    )

    assert migrated.status_code == 200
    body = migrated.json()
    assert body["request"]["strategy"]["params"] == {"threshold": 0}
    assert body["execution_policy"]["cost"]["fixed_fee"] == 0
    assert body["execution_policy"]["cost"]["min_commission"] == 2
    assert body["notices"] == [{
        "code": "legacy_execution_params_removed",
        "fields": ["cost_bps", "cost_model"],
        "message": "已将旧费用参数移出策略，本次沿用历史记录保存的引擎配置。",
    }]

    unknown = {**request, "strategy": {**request["strategy"], "params": {
        "threshold": 0, "cost_bps": 2.2, "cost_model": "real", "unknown_business": 1,
    }}}
    unknown["execution_policy"] = serialize_execution_policy(policy)
    unsupported = client.post("/backtest/prepare", json=unknown)
    assert unsupported.status_code == 400
    assert "unknown_business" in unsupported.json()["detail"]


def test_expected_source_hash_mismatch_returns_conflict_without_creating_task(tmp_path, monkeypatch) -> None:
    client, settings = _client(tmp_path, monkeypatch)
    request = _base_request()
    request["expected_source_hash"] = "0" * 64

    response = client.post("/backtest/run", json=request)

    assert response.status_code == 409
    assert response.json()["code"] == "strategy_source_changed"
    assert not settings.paths.result_dir.exists()


def test_background_submission_persists_complete_request_snapshot_before_executor_submit(
    tmp_path, monkeypatch
) -> None:
    from app.backtest import environment

    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    monkeypatch.setattr(
        environment,
        "environment_config_path",
        lambda _settings: tmp_path / "config" / "engine_environment.json",
    )
    tasks = TaskService(settings.paths.result_dir)
    service = BacktestExecutionService(settings, tasks)
    payload = _base_request()
    payload["engine_overrides"] = {
        "cost": {"commission_bps": 0, "min_commission": 0, "allow_fractional": False},
        "fee_schedule": [],
    }
    payload["expected_source_hash"] = hashlib.sha256(SOURCE.encode()).hexdigest()
    observed = {}

    def capture_executor_submit(function, command, task_id, control):
        task = tasks.get(task_id)
        observed["task"] = task
        observed["command"] = command
        observed["control"] = control
        return None

    monkeypatch.setattr(service._executor, "submit", capture_executor_submit)
    try:
        task = service.submit(
            RunCommand(entry="unified", payload={**payload, "persist": True}),
            submission_id="c4eeb50c-0f77-4c3a-9c58-f4d72a1ff610",
        )

        saved = observed["task"]
        request_snapshot = saved.input_snapshot["request_snapshot"]
        normalized = request_snapshot["request"]
        assert saved.task_id == task.task_id
        assert saved.status == "queued"
        assert saved.input_snapshot["submission_fingerprint"]
        assert request_snapshot["strategy"]["source_hash"] == hashlib.sha256(SOURCE.encode()).hexdigest()
        assert normalized["strategy"]["params"] == {"threshold": 0}
        assert normalized["universe"] == ["stock:600000.SH"]
        assert normalized["initial_cash"] == 250000.0
        assert normalized["adjust"] == "hfq"
        assert normalized["execution_policy"] == request_snapshot["policy"]["value"]
        assert request_snapshot["policy"]["value"]["cost"]["commission_bps"] == 0
        assert request_snapshot["policy"]["value"]["cost"]["allow_fractional"] is False
        assert request_snapshot["policy"]["value"]["fee_schedule"] == []
        assert observed["command"].prepared_settings.source_hash == request_snapshot["strategy"]["source_hash"]
        assert "engine_overrides" not in observed["command"].payload
        assert "expected_source_hash" not in observed["command"].payload
    finally:
        service.shutdown(wait=True)


def test_queued_worker_uses_frozen_source_params_and_policy_after_request_and_catalog_change(
    tmp_path, monkeypatch
) -> None:
    from app.backtest import environment

    def source_version(label: str, threshold: int) -> str:
        return f'''from app.backtest.strategy import DecisionStrategy
from app.backtest.data import DataRequirements
from app.backtest.orders import BookSpec
class FrozenStrategy(DecisionStrategy):
    key = "frozen-settings"
    label = "{label}"
    default_params = {{"threshold": {threshold}}}
    def requirements(self):
        return DataRequirements(assets=("stock:600000.SH",))
    def books(self):
        return (BookSpec(book_id="frozen-book", weight=0.6),)
'''

    source_at_submit = source_version("Before", 4)
    source_after_submit = source_version("After", 99)
    current_source = {"value": source_at_submit}
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    monkeypatch.setattr(
        environment,
        "environment_config_path",
        lambda _settings: tmp_path / "config" / "engine_environment.json",
    )
    tasks = TaskService(settings.paths.result_dir)
    service = BacktestExecutionService(settings, tasks)
    payload = {
        "strategy": {"name": "frozen-settings", "params": {}},
        "universe": ["stock:000001.SZ"],
        "start_date": "20240102",
        "end_date": "20240131",
        "initial_cash": 250000,
        "adjust": "hfq",
        "engine_overrides": {"cost": {"commission_bps": 0}, "fee_schedule": []},
        "persist": True,
    }
    command = RunCommand(entry="unified", payload=payload)
    retry_command = deepcopy(command)
    queued = {}
    observed = {}

    monkeypatch.setattr(loader, "canonical_key", lambda name: name)
    monkeypatch.setattr(loader, "read_source", lambda _key: current_source["value"])

    def defer(function, frozen_command, task_id, control):
        queued.update(function=function, command=frozen_command, task_id=task_id, control=control)
        saved = tasks.get(task_id).input_snapshot["request_snapshot"]
        assert saved["request"]["execution_policy"] == saved["policy"]["value"]
        return None

    monkeypatch.setattr(service._executor, "submit", defer)
    try:
        first = service.submit(command, submission_id="c4eeb50c-0f77-4c3a-9c58-f4d72a1ff611")
        current_source["value"] = source_after_submit
        duplicate = service.submit(retry_command, submission_id="c4eeb50c-0f77-4c3a-9c58-f4d72a1ff611")
        assert duplicate.input_snapshot == first.input_snapshot

        payload["strategy"]["params"]["threshold"] = 123
        payload["engine_overrides"]["cost"]["commission_bps"] = 123

        def no_catalog_reload(*_args, **_kwargs):
            raise AssertionError("queued execution must use its frozen source")

        monkeypatch.setattr(loader, "read_source", no_catalog_reload)

        from app.backtest.data import EngineData

        monkeypatch.setattr(
            adapters,
            "prepare_engine_data",
            lambda *_args, **_kwargs: EngineData(bars={}, series={}, features={}, selections={}, provenance={}),
        )

        def capture_run(_self, strategy, _data, scope, **kwargs):
            observed["params"] = dict(strategy.params)
            observed["scope"] = scope
            observed["policy"] = serialize_execution_policy(kwargs["execution_policy"])
            return _EngineResult(observed["policy"])

        monkeypatch.setattr(BacktestEngine, "run", capture_run)
        queued["function"](queued["command"], queued["task_id"], queued["control"])

        final = tasks.get(first.task_id)
        assert final.status == "succeeded"
        assert observed["params"] == {"threshold": 4}
        assert observed["scope"].start_date == "20240102"
        assert observed["scope"].end_date == "20240131"
        assert observed["scope"].adjust.value == "hfq"
        assert observed["policy"]["cost"]["commission_bps"] == 0
        assert observed["policy"]["cost"]["fixed_fee"] == 5
        assert observed["policy"]["cost"]["min_commission"] == 0
        assert observed["policy"]["fee_schedule"] == []
        assert observed["policy"]["books"] == [{"book_id": "frozen-book", "weight": 0.6}]

        frozen_snapshot = first.input_snapshot["request_snapshot"]
        run = BacktestRunStore(settings.paths.result_dir).get(final.result_ref["id"])
        assert frozen_snapshot["strategy"]["source_hash"] == hashlib.sha256(source_at_submit.encode()).hexdigest()
        assert frozen_snapshot["request"]["strategy"]["params"] == observed["params"]
        assert frozen_snapshot["request"]["execution_policy"] == observed["policy"]
        assert run.request_snapshot["request"]["execution_policy"] == run.request_snapshot["policy"]["value"]
        assert run.result["payload"]["execution_policy"] == frozen_snapshot["policy"]["value"]
    finally:
        service.shutdown(wait=True)


class _EngineResult:
    trades = ()

    def __init__(self, execution_policy):
        self.execution_policy = execution_policy

    def to_dict(self):
        return {"strategy_name": "frozen-settings", "payload": {"execution_policy": self.execution_policy}}


def test_background_persistence_failure_never_submits_executor_work(tmp_path, monkeypatch) -> None:
    from app.backtest import environment

    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    monkeypatch.setattr(
        environment,
        "environment_config_path",
        lambda _settings: tmp_path / "config" / "engine_environment.json",
    )
    tasks = TaskService(settings.paths.result_dir)
    service = BacktestExecutionService(settings, tasks)
    calls = []
    monkeypatch.setattr(service._executor, "submit", lambda *args, **kwargs: calls.append((args, kwargs)))
    monkeypatch.setattr(
        tasks._store,
        "save",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("injected task write failure")),
    )
    try:
        try:
            service.submit(
                RunCommand(entry="unified", payload={"strategy": {"name": "test-settings", "source": SOURCE}}),
                submission_id="c4eeb50c-0f77-4c3a-9c58-f4d72a1ff612",
            )
        except Exception as exc:
            assert getattr(exc, "status_code", None) == 500
        else:
            raise AssertionError("submit must report task persistence failure")
        assert calls == []
    finally:
        service.shutdown(wait=True)
