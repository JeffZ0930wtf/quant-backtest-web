from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.backtest.commands import RunCommand
from app.backtest.execution import BacktestExecutionService
from app.backtest.orders import serialize_execution_policy
from app.backtest.runs import BacktestRunStatus, BacktestRunStore
from app.core.config import PathSettings, Settings
from app.market.scope import AssetRef, MarketScope
from app.tasks.service import TaskService


ACTIVE_KEYS = ("0AMV_multidx", "b1-gate-v5")


class _Result:
    trades: list[object] = []

    def __init__(self, key: str, execution_policy=None) -> None:
        self.key = key
        self.execution_policy = execution_policy

    def to_dict(self) -> dict[str, object]:
        payload = {"engine": "BacktestEngine"}
        if self.execution_policy is not None:
            payload["execution_policy"] = serialize_execution_policy(self.execution_policy)
        return {
            "strategy_name": self.key,
            "payload": payload,
            "metrics": {"total_return": 0.0, "max_drawdown": 0.0, "trade_count": 0},
            "trades": [],
            "equity_curve": [],
        }


@pytest.mark.parametrize("key", ACTIVE_KEYS)
def test_selected_real_sources_reach_prepare_and_one_engine_run_then_persist(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    key: str,
) -> None:
    from app.backtest import adapters
    from app.backtest.engine import BacktestEngine
    from app.backtest.data import EngineData
    from app.backtest.strategy import DecisionStrategy
    from app.strategy_runtime import loader

    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    tasks = TaskService(settings.paths.result_dir)
    service = BacktestExecutionService(settings, tasks)
    prepare_calls: list[tuple[object, object, object]] = []
    engine_calls: list[tuple[object, object, object, dict[str, object]]] = []

    def prepare(requirements, scope, active_settings, *, progress=None):
        prepare_calls.append((requirements, scope, active_settings))
        return EngineData(bars={}, series={}, features={}, selections={}, provenance={"fixture": "integration"})

    def run(self, strategy, data, scope, *, initial_cash=1_000_000.0, execution_policy=None, progress=None):
        engine_calls.append((strategy, data, scope, {
            "initial_cash": initial_cash,
            "execution_policy": execution_policy,
        }))
        return _Result(key)

    def forbidden_old_path(*_args, **_kwargs):
        raise AssertionError("retired strategy or portfolio execution path was called")

    monkeypatch.setattr(adapters, "needs_worker", lambda requirements: False)  # observe in-process calls
    monkeypatch.setattr(adapters, "prepare_engine_data", prepare, raising=False)
    monkeypatch.setattr(BacktestEngine, "run", run)
    for name in ("run_strategy", "_execute", "UnifiedBacktest", "PortfolioBacktestEngine"):
        monkeypatch.setattr(adapters, name, forbidden_old_path, raising=False)

    strategy = loader.load_strategy(key)
    assert isinstance(strategy, DecisionStrategy)
    assert not hasattr(strategy, "run")
    assert not hasattr(strategy, "run_backtest")

    command = RunCommand(
        entry="unified",
        payload={
            "strategy": {"name": key, "params": {}},
            "universe": ["stock:300394.SZ"],
            "start_date": "20240102",
            "end_date": "20240105",
            "initial_cash": 250_000.0,
            "adjust": "qfq",
        },
        persist=True,
    )
    outcome = service.run(command)

    assert outcome.backtest_id
    assert outcome.task_id
    assert len(prepare_calls) == 1
    requirements, scope, received_settings = prepare_calls[0]
    assert requirements == strategy.requirements()
    assert isinstance(scope, MarketScope)
    declared_assets = [AssetRef.parse(item) for item in requirements.assets]
    assert scope.assets == (declared_assets or [AssetRef.parse("stock:300394.SZ")])
    assert received_settings is settings
    assert len(engine_calls) == 1
    used_strategy, data, engine_scope, options = engine_calls[0]
    assert used_strategy.key == key
    assert isinstance(data, EngineData)
    assert engine_scope == scope
    assert options["initial_cash"] == 250_000.0
    assert outcome.payload["strategy_name"] == key
    assert outcome.payload["payload"]["engine"] == "BacktestEngine"

    saved = BacktestRunStore(settings.paths.result_dir).get(outcome.backtest_id)
    assert saved.status is BacktestRunStatus.SUCCESS
    assert saved.result == outcome.payload
    assert saved.request_snapshot["strategy"]["key"] == key
    assert saved.request_snapshot["strategy"]["source_hash"]
    assert "source" not in saved.request_snapshot["strategy"]


def test_persist_false_runs_same_service_without_writing_history(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.backtest import adapters
    from app.backtest.engine import BacktestEngine
    from app.backtest.data import EngineData

    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    tasks = TaskService(settings.paths.result_dir)
    service = BacktestExecutionService(settings, tasks)
    calls: list[str] = []

    monkeypatch.setattr(
        adapters,
        "prepare_engine_data",
        lambda *args, progress=None: EngineData(bars={}, series={}, features={}, selections={}, provenance={}),
        raising=False,
    )

    def run(self, strategy, data, scope, *, initial_cash=1_000_000.0, execution_policy=None, progress=None):
        calls.append(strategy.key)
        return _Result(strategy.key)

    monkeypatch.setattr(adapters, "needs_worker", lambda requirements: False)  # observe in-process calls
    monkeypatch.setattr(BacktestEngine, "run", run)

    outcome = service.run(
        RunCommand(
            entry="unified",
            payload={
                "strategy": {"name": "b1-gate-v5", "params": {}},
                "universe": ["stock:300394.SZ"],
                "start_date": "20240102",
                "end_date": "20240105",
            },
            persist=False,
        )
    )

    assert calls == ["b1-gate-v5"]
    assert outcome.backtest_id is None
    assert outcome.task_id
    assert tasks.get(outcome.task_id).status == "succeeded"
    assert not (tmp_path / "results" / "backtests").exists()


def test_cli_strategy_run_uses_the_same_single_engine_service_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    from click.testing import CliRunner

    from app import cli as cli_module
    from app.backtest import adapters
    from app.backtest.data import EngineData
    from app.backtest.engine import BacktestEngine

    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    prepare_calls = []
    engine_calls = []
    monkeypatch.setattr(cli_module, "get_settings", lambda: settings)
    monkeypatch.setattr(adapters, "needs_worker", lambda requirements: False)  # observe in-process calls
    monkeypatch.setattr(
        adapters,
        "prepare_engine_data",
        lambda requirements, scope, active_settings, *, progress=None: (
            prepare_calls.append((requirements, scope, active_settings))
            or EngineData(bars={}, series={}, features={}, selections={}, provenance={})
        ),
    )
    monkeypatch.setattr(
        BacktestEngine,
        "run",
        lambda _self, strategy, data, scope, **options: (
            engine_calls.append((strategy, data, scope, options)) or _Result(strategy.key)
        ),
    )

    result = CliRunner().invoke(cli_module.cli, [
        "strategy", "run", "b1-gate-v5", "--asset", "stock:300394.SZ",
        "--start-date", "20240102", "--end-date", "20240105", "--adjust", "qfq",
    ])

    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["backtest_id"]
    assert len(prepare_calls) == len(engine_calls) == 1
    requirements, prepared_scope, used_settings = prepare_calls[0]
    strategy, _data, engine_scope, options = engine_calls[0]
    assert requirements == strategy.requirements()
    assert prepared_scope == engine_scope
    assert used_settings is settings
    assert strategy.key == "b1-gate-v5"
    assert options["initial_cash"] == 1_000_000.0



def test_legacy_portfolio_and_saved_configuration_execution_return_gone(
    tmp_path: Path,
) -> None:
    from app.backtest.commands import ExecutionError, RunCommand

    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    service = BacktestExecutionService(settings, TaskService(settings.paths.result_dir))

    for command in (
        RunCommand(entry="portfolio", payload={}),
        RunCommand(entry="portfolio_rule", payload={}),
        RunCommand(entry="unified", payload={}, configuration_id="retired-config"),
    ):
        with pytest.raises(ExecutionError) as raised:
            service.run(command)
        assert raised.value.status_code == 410


def test_archived_strategy_name_is_rejected_with_gone_status_before_data_access(
    tmp_path: Path,
) -> None:
    from app.backtest.commands import ExecutionError, RunCommand

    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    service = BacktestExecutionService(settings, TaskService(settings.paths.result_dir))

    with pytest.raises(ExecutionError) as raised:
        service.run(
            RunCommand(
                entry="unified",
                payload={
                    "strategy": {"name": "buy-and-hold"},
                    "universe": ["stock:300394.SZ"],
                    "start_date": "20240102",
                    "end_date": "20240105",
                },
            )
        )

    assert raised.value.status_code == 410
    assert "retired" in raised.value.response_body["detail"].lower()



def test_b1_universe_uses_only_local_stocks_and_keeps_explicit_subset(tmp_path: Path) -> None:
    from app.backtest.adapters import _scope_assets, _unified_request
    from app.backtest.data import DataRequirements
    from app.core.config import PathSettings, Settings
    from app.market.scope import AssetType

    data_dir = tmp_path / "data"
    for relative in (
        "stock/daily/code=300394.SZ/data.parquet",
        "stock/daily/code=002786.SZ/data.parquet",
        "etf/daily/code=512100.SH/data.parquet",
    ):
        path = data_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
    settings = Settings(paths=PathSettings(data_dir=data_dir, result_dir=tmp_path / "results"))
    requirements = DataRequirements(universe="all_a", selection="b1")

    empty = _unified_request({"strategy": {"name": "b1-gate-v5"}})
    all_local = _scope_assets(empty, requirements, settings)
    assert {asset.key for asset in all_local} == {"stock:300394.SZ", "stock:002786.SZ"}
    assert all(asset.asset_type is AssetType.STOCK for asset in all_local)

    subset = _unified_request({
        "strategy": {"name": "b1-gate-v5"},
        "universe": ["stock:300394.SZ"],
    })
    selected = _scope_assets(subset, requirements, settings)
    assert [asset.key for asset in selected] == ["stock:300394.SZ"]


def test_amv_declared_sleeve_assets_override_stale_form_universe(tmp_path: Path) -> None:
    from app.backtest.adapters import _scope_assets, _unified_request
    from app.backtest.data import DataRequirements
    from app.core.config import PathSettings, Settings

    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    sleeves = ("index:932000.CSI", "index:000905.SH", "index:000300.SH")
    requirements = DataRequirements(assets=sleeves, price_source="amv_reference")
    request = _unified_request({
        "strategy": {"name": "0AMV_multidx"},
        "universe": ["stock:300394.SZ"],
    })

    assert [asset.key for asset in _scope_assets(request, requirements, settings)] == list(sleeves)



def test_signal_linked_backtest_request_is_gone_before_signal_lookup(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from app.core.config import PathSettings, Settings
    from app.main import create_app

    client = TestClient(create_app(Settings(paths=PathSettings(
        data_dir=tmp_path / "data",
        result_dir=tmp_path / "results",
    ))))
    response = client.post(
        "/backtest/run",
        json={
            "strategy": {"name": "0AMV_multidx"},
            "signal_run_id": "sig_" + "1" * 32,
            "universe": ["index:932000.CSI"],
            "start_date": "20240102",
            "end_date": "20240105",
        },
    )

    assert response.status_code == 410
    assert "signal" in response.json()["detail"].lower()



def test_legacy_engine_history_stays_readable_but_replay_is_retired(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.backtest.replay import ReplayService
    from app.backtest.results import HistoryError
    from app.backtest.runs import BacktestRunStore
    from app.core.config import PathSettings, Settings
    from app.tasks.service import TaskService

    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    store = BacktestRunStore(settings.paths.result_dir)
    record = store.create(
        "amv-0amv",
        {"assets": [{"asset_type": "index", "code": "932000.CSI"}]},
        request_snapshot={
            "schema_version": 1,
            "command_entry": "unified",
            "request": {"strategy": {"name": "amv-0amv", "params": {"price_source": "reference"}}},
            "strategy_id": "builtin:amv-0amv",
            "engine": "legacy",
        },
    )
    store.save_success(record, {
        "strategy_name": "amv-0amv",
        "payload": {"entry": "backtest/run"},
        "metrics": {"total_return": 0.1, "max_drawdown": -0.02},
    })
    replay = ReplayService(settings, TaskService(settings.paths.result_dir))

    inspected = replay.inspect(record.backtest_id)
    assert inspected["replayable"] is False
    assert inspected["exact_available"] is False
    assert "legacy_engine_history_read_only" in inspected["reason_codes"]
    history_path = store._record_path(record.backtest_id)
    history_bytes = history_path.read_bytes()
    with TestClient(create_app(settings)) as client:
        assert client.get(f"/backtests/{record.backtest_id}").status_code == 200
        check = client.post(f"/backtests/{record.backtest_id}/replay", json={"check_only": True})
        assert check.status_code == 200
        assert check.json()["exact_available"] is False
        assert "legacy_engine_history_read_only" in check.json()["reason_codes"]
        retired = client.post(f"/backtests/{record.backtest_id}/replay", json={})
        assert retired.status_code == 410
        assert retired.json()["detail"]["code"] == "legacy_engine_history_read_only"
    with pytest.raises(HistoryError) as raised:
        replay.run(record.backtest_id)
    assert raised.value.status_code == 410
    assert "read only" in raised.value.detail["message"].lower()
    assert store.get(record.backtest_id).result["strategy_name"] == "amv-0amv"
    assert history_path.read_bytes() == history_bytes



def test_single_engine_service_pipeline_with_editable_source_fixture(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.backtest import adapters
    from app.backtest.commands import RunCommand
    from app.backtest.data import EngineData
    from app.backtest.engine import BacktestEngine
    from app.backtest.execution import BacktestExecutionService
    from app.backtest.runs import BacktestRunStore, BacktestRunStatus
    from app.core.config import PathSettings, Settings
    from app.strategy_runtime import loader
    from app.tasks.service import TaskService

    source_dir = tmp_path / "strategies"
    source = '''from app.backtest.strategy import DecisionStrategy\nfrom app.backtest.data import DataRequirements\n\nclass EditableB1(DecisionStrategy):\n    key = \"b1-gate-v5\"\n    label = \"Editable B1\"\n    default_params = {\"threshold\": 2}\n    def requirements(self):\n        return DataRequirements()\n    def on_bar(self, ctx):\n        pass\n'''
    loader.save_source("b1-gate-v5", source, directory=source_dir)
    monkeypatch.setattr(loader, "STRATEGY_DIR", source_dir)

    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    service = BacktestExecutionService(settings, TaskService(settings.paths.result_dir))
    prepared: list[tuple[object, object, object]] = []
    executed: list[str] = []

    def prepare(requirements, scope, current_settings, *, progress=None):
        prepared.append((requirements, scope, current_settings))
        return EngineData(bars={}, series={}, features={}, selections={}, provenance={"input_identities": []})

    def run(self, strategy, data, scope, *, initial_cash, execution_policy, progress=None):
        executed.append(strategy.key)
        assert data.provenance["input_identities"] == []
        return _Result(strategy.key)

    monkeypatch.setattr(adapters, "prepare_engine_data", prepare)
    monkeypatch.setattr(BacktestEngine, "run", run)
    monkeypatch.setattr(adapters, "_execute", lambda *_args, **_kwargs: pytest.fail("old execution helper called"), raising=False)

    outcome = service.run(
        RunCommand(
            entry="unified",
            payload={
                "strategy": {"name": "b1-gate-v5", "params": {"threshold": 3}},
                "universe": ["stock:300394.SZ"],
                "start_date": "20240102",
                "end_date": "20240105",
            },
        )
    )

    assert len(prepared) == len(executed) == 1
    requirements, scope, current_settings = prepared[0]
    assert requirements == loader.load_strategy("b1-gate-v5", {"threshold": 3}).requirements()
    assert [asset.key for asset in scope.assets] == ["stock:300394.SZ"]
    assert current_settings is settings
    assert executed == ["b1-gate-v5"]
    assert outcome.backtest_id
    run = BacktestRunStore(settings.paths.result_dir).get(outcome.backtest_id)
    assert run.status is BacktestRunStatus.SUCCESS
    assert run.result == outcome.payload
    assert run.request_snapshot["strategy"]["source_hash"]



def test_backtest_run_accepts_source_only_and_still_calls_the_single_engine(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.backtest import adapters
    from app.backtest.commands import RunCommand
    from app.backtest.data import EngineData
    from app.backtest.engine import BacktestEngine
    from app.backtest.execution import BacktestExecutionService
    from app.backtest.runs import BacktestRunStore
    from app.core.config import PathSettings, Settings
    from app.tasks.service import TaskService

    source = '''from app.backtest.strategy import DecisionStrategy\nfrom app.backtest.data import DataRequirements\n\nclass InlineB1(DecisionStrategy):\n    key = \"b1-gate-v5\"\n    label = \"Inline B1\"\n    default_params = {\"threshold\": 2}\n    def requirements(self):\n        return DataRequirements()\n    def on_bar(self, ctx):\n        pass\n'''
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    service = BacktestExecutionService(settings, TaskService(settings.paths.result_dir))
    calls: list[str] = []
    monkeypatch.setattr(
        adapters,
        "prepare_engine_data",
        lambda *args, progress=None: EngineData(bars={}, series={}, features={}, selections={}, provenance={}),
    )

    def run(self, strategy, data, scope, **kwargs):
        calls.append(strategy.key)
        return _Result(strategy.key)

    monkeypatch.setattr(BacktestEngine, "run", run)

    outcome = service.run(
        RunCommand(
            entry="unified",
            payload={
                "strategy": {"source": source, "params": {"threshold": 4}},
                "universe": ["stock:300394.SZ"],
                "start_date": "20240102",
                "end_date": "20240105",
            },
        )
    )

    assert calls == ["b1-gate-v5"]
    assert outcome.backtest_id
    saved = BacktestRunStore(settings.paths.result_dir).get(outcome.backtest_id)
    assert saved.request_snapshot["strategy"]["source_hash"]
    assert saved.request_snapshot["strategy"]["params"]["threshold"] == 4



def test_unknown_named_strategy_without_root_source_is_not_retired_alias(tmp_path: Path) -> None:
    from app.backtest.commands import ExecutionError, RunCommand
    from app.backtest.execution import BacktestExecutionService
    from app.core.config import PathSettings, Settings
    from app.tasks.service import TaskService

    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    service = BacktestExecutionService(settings, TaskService(settings.paths.result_dir))

    with pytest.raises(ExecutionError) as raised:
        service.run(RunCommand(
            entry="unified",
            payload={"strategy": {"name": "custom-strategy-without-file"}},
        ))

    assert raised.value.status_code == 404
    assert "not found" in raised.value.response_body["detail"].lower()



def test_real_amv_root_source_prepares_inputs_and_runs_once_in_shared_engine(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi.testclient import TestClient

    from app.backtest import adapters
    from app.backtest.engine import BacktestEngine
    from app.backtest.runs import BacktestRunStore, BacktestRunStatus
    from app.core.config import PathSettings, Settings, get_settings
    from app.main import create_app
    from app.strategy_runtime import loader

    fixture_settings = get_settings()
    settings = Settings(paths=PathSettings(
        data_dir=fixture_settings.paths.data_dir,
        result_dir=tmp_path / "results",
    ))
    input_calls: list[tuple[object, object, object]] = []
    engine_calls: list[tuple[object, object, object]] = []
    actual_prepare = adapters.prepare_engine_data
    actual_run = BacktestEngine.run

    def observe_prepare(requirements, scope, current_settings, *, progress=None):
        input_calls.append((requirements, scope, current_settings))
        return actual_prepare(requirements, scope, current_settings, progress=progress)

    def observe_run(self, strategy, data, scope, **kwargs):
        engine_calls.append((strategy, data, scope))
        return actual_run(self, strategy, data, scope, **kwargs)

    monkeypatch.setattr(adapters, "prepare_engine_data", observe_prepare)
    monkeypatch.setattr(BacktestEngine, "run", observe_run)

    with TestClient(create_app(settings)) as client:
        response = client.post("/backtest/run", json={
            "strategy": {"name": "0AMV_multidx", "params": {}},
            "universe": ["etf:512100.SH"],
            "start_date": "20240102",
            "end_date": "20240628",
            "initial_cash": 1_000_000.0,
            "adjust": "qfq",
        })
    assert response.status_code == 200, response.text

    source = loader.read_source("0AMV_multidx")
    assert len(input_calls) == len(engine_calls) == 1
    requirements, prepared_scope, prepared_settings = input_calls[0]
    strategy, engine_data, engine_scope = engine_calls[0]
    assert requirements.price_source == "warehouse"
    assert {asset.key for asset in prepared_scope.assets} == {
        "index:932000.CSI", "index:000905.SH", "index:000300.SH",
    }
    assert prepared_settings is settings
    assert strategy.key == "0AMV_multidx"
    assert engine_data.bars
    assert engine_scope == prepared_scope
    backtest_id = response.json()["backtest_id"]
    record = BacktestRunStore(settings.paths.result_dir).get(backtest_id)
    assert record.status is BacktestRunStatus.SUCCESS
    response_payload = {key: value for key, value in response.json().items() if key != "backtest_id"}
    assert record.result == response_payload
    frozen = loader.freeze_source(source)
    assert "class MarketTiming" in frozen and "from strategies.blocks." not in frozen
    assert record.request_snapshot["strategy"]["source_hash"] == __import__("hashlib").sha256(frozen.encode()).hexdigest()
    assert "cost_bps" not in record.request_snapshot["strategy"]["params"]
    assert record.request_snapshot["policy"]["value"]["cost"]["commission_bps"] == 0.8
    assert record.request_snapshot["policy"]["value"]["cost"]["fixed_fee"] == 5
    history = TestClient(create_app(settings)).get(f"/backtests/{backtest_id}")
    effective_request = history.json()["request_snapshot"]["request"]
    assert effective_request["strategy"] == {
        "key": "0AMV_multidx",
        "name": "0AMV_multidx",
        "params": record.request_snapshot["strategy"]["params"],
    }
    assert effective_request["universe"] == [
        "index:932000.CSI", "index:000905.SH", "index:000300.SH",
    ]
    assert effective_request["start_date"] == "20240102"
    assert effective_request["end_date"] == "20240628"
    assert effective_request["initial_cash"] == 1_000_000.0
    assert effective_request["adjust"] == "qfq"
    body = response.json()
    assert body["trade_analysis"]["stats"]["fill_count"] == len(body["trades"])
    assert body["trade_analysis"]["stats"]["closed_round_trips"] == body["metrics"]["trade_count"]
    assert body["trade_analysis"]["stats"]["open_position_count"] == len(body["payload"]["open_positions"])
    assert all(float(item["quantity"]) > 0 for item in body["payload"]["open_positions"])


def test_http_b1_scope_expands_local_stocks_and_preserves_an_explicit_subset(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi.testclient import TestClient

    from app.backtest import adapters
    from app.backtest.data import EngineData
    from app.backtest.engine import BacktestEngine
    from app.backtest.runs import BacktestRunStore
    from app.core.config import PathSettings, Settings
    from app.main import create_app

    data_dir = tmp_path / "data"
    for relative in (
        "stock/daily/code=300394.SZ/data.parquet",
        "stock/daily/code=002786.SZ/data.parquet",
        "etf/daily/code=512100.SH/data.parquet",
    ):
        path = data_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
    settings = Settings(paths=PathSettings(data_dir=data_dir, result_dir=tmp_path / "results"))
    prepared_scopes = []
    engine_scopes = []

    def prepare(requirements, scope, _settings, *, progress=None):
        prepared_scopes.append((requirements, scope))
        return EngineData(bars={}, series={}, features={}, selections={}, provenance={})

    def run(_self, strategy, data, scope, **_kwargs):
        engine_scopes.append((strategy, data, scope))
        return _Result(strategy.key)

    monkeypatch.setattr(adapters, "needs_worker", lambda requirements: False)  # observe in-process calls
    monkeypatch.setattr(adapters, "prepare_engine_data", prepare)
    monkeypatch.setattr(BacktestEngine, "run", run)
    client = TestClient(create_app(settings))

    empty = client.post("/backtest/run", json={
        "strategy": {"name": "b1-gate-v5"}, "universe": [],
        "start_date": "20240102", "end_date": "20240105",
    })
    explicit = client.post("/backtest/run", json={
        "strategy": {"name": "b1-gate-v5"}, "universe": ["stock:300394.SZ"],
        "start_date": "20240102", "end_date": "20240105",
    })

    assert empty.status_code == explicit.status_code == 200
    assert {asset.key for asset in prepared_scopes[0][1].assets} == {"stock:300394.SZ", "stock:002786.SZ"}
    assert [asset.key for asset in prepared_scopes[1][1].assets] == ["stock:300394.SZ"]
    assert all(scope == prepared_scopes[index][1] for index, (_strategy, _data, scope) in enumerate(engine_scopes))
    assert len(prepared_scopes) == len(engine_scopes) == 2
    store = BacktestRunStore(settings.paths.result_dir)
    expanded = store.get(empty.json()["backtest_id"]).request_snapshot["request"]
    subset = store.get(explicit.json()["backtest_id"]).request_snapshot["request"]
    assert expanded["universe"] == ["stock:002786.SZ", "stock:300394.SZ"]
    assert subset["universe"] == ["stock:300394.SZ"]
    assert expanded["strategy"]["key"] == subset["strategy"]["key"] == "b1-gate-v5"
    assert expanded["start_date"] == subset["start_date"] == "20240102"
    assert expanded["end_date"] == subset["end_date"] == "20240105"
    assert expanded["initial_cash"] == subset["initial_cash"] == 1_000_000.0
    assert expanded["adjust"] == subset["adjust"] == "qfq"


def test_http_amv_declared_sleeves_override_a_stale_form_universe(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi.testclient import TestClient

    from app.backtest import adapters
    from app.backtest.data import EngineData
    from app.backtest.engine import BacktestEngine
    from app.core.config import PathSettings, Settings
    from app.main import create_app

    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    seen = []
    monkeypatch.setattr(adapters, "prepare_engine_data", lambda requirements, scope, _settings, *, progress=None: (
        seen.append((requirements, scope)) or EngineData(bars={}, series={}, features={}, selections={}, provenance={})
    ))
    monkeypatch.setattr(BacktestEngine, "run", lambda _self, strategy, _data, scope, **_kwargs: (
        seen.append((strategy, scope)) or _Result(strategy.key)
    ))
    response = TestClient(create_app(settings)).post("/backtest/run", json={
        "strategy": {"name": "0AMV_multidx", "params": {}},
        "universe": ["etf:512100.SH"], "start_date": "20240102", "end_date": "20240105",
    })

    expected = {"index:932000.CSI", "index:000905.SH", "index:000300.SH"}
    assert response.status_code == 200
    assert {asset.key for asset in seen[0][1].assets} == expected
    assert {asset.key for asset in seen[1][1].assets} == expected
    assert len(seen) == 2


def test_http_source_only_sdk_strategy_runs_through_one_engine_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi.testclient import TestClient

    from app.backtest import adapters
    from app.backtest.data import EngineData
    from app.backtest.engine import BacktestEngine
    from app.core.config import PathSettings, Settings
    from app.main import create_app

    source = '''from app.backtest.strategy import DecisionStrategy\nfrom app.backtest.data import DataRequirements\n\nclass Inline(DecisionStrategy):\n    key = "inline-http"\n    label = "Inline HTTP"\n    default_params = {"threshold": 2, "lag": 3}\n    def requirements(self):\n        return DataRequirements()\n    def on_bar(self, ctx):\n        pass\n'''
    prepared = []
    executed = []

    def prepare(requirements, scope, _settings, *, progress=None):
        prepared.append((requirements, scope))
        return EngineData(
            bars={}, series={}, features={}, selections={},
            provenance={"price_source": f"fixture-{len(prepared)}"},
        )

    def run(_self, strategy, data, scope, **kwargs):
        executed.append((strategy, data, scope))
        return _Result(strategy.key, kwargs["execution_policy"])

    monkeypatch.setattr(adapters, "prepare_engine_data", prepare)
    monkeypatch.setattr(BacktestEngine, "run", run)
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    client = TestClient(create_app(settings))
    response = client.post("/backtest/run", json={
        "strategy": {"source": source, "params": {"threshold": 4}},
        "universe": ["stock:300394.SZ"], "start_date": "20240102", "end_date": "20240105",
        "initial_cash": 350000.0, "adjust": "hfq",
    })

    assert response.status_code == 200, response.text
    assert len(prepared) == len(executed) == 1
    assert prepared[0][0] == executed[0][0].requirements()
    assert executed[0][0].key == "inline-http"
    assert executed[0][0].params == {"threshold": 4, "lag": 3}
    assert response.json()["strategy_name"] == "inline-http"
    backtest_id = response.json()["backtest_id"]
    detail = client.get(f"/backtests/{backtest_id}")
    assert detail.status_code == 200
    projection = detail.json()["request_snapshot"]["request"]
    assert projection == {
        "strategy": {
            "key": "inline-http",
            "name": "inline-http",
            "params": {"threshold": 4, "lag": 3},
        },
        "universe": ["stock:300394.SZ"],
        "start_date": "20240102",
        "end_date": "20240105",
        "initial_cash": 350000.0,
        "adjust": "hfq",
        "execution_policy": detail.json()["request_snapshot"]["policy"]["value"],
    }
    assert projection["execution_policy"] == detail.json()["request_snapshot"]["policy"]["value"]
    assert projection["execution_policy"] == detail.json()["result"]["payload"]["execution_policy"]
    task_rows = client.get("/tasks?kind=backtest").json()["tasks"]
    task = next(item for item in task_rows if item["legacy_ref"]["id"] == backtest_id)
    assert task["input_snapshot"]["request"] == projection
    assert task["input_snapshot"]["strategy_name"] == "inline-http"
    assert task["input_snapshot"]["params"] == projection["strategy"]["params"]
    assert task["input_snapshot"]["universe"] == ["stock:300394.SZ"]
    assert task["input_snapshot"]["initial_cash"] == 350000.0
    assert task["input_snapshot"]["adjust"] == "hfq"

    changed_source = source.replace('label = "Inline HTTP"', 'label = "Inline HTTP revised"')
    second = client.post("/backtest/run", json={
        "strategy": {"source": changed_source, "params": {"threshold": 4}},
        "universe": ["stock:300394.SZ"], "start_date": "20240102", "end_date": "20240105",
        "initial_cash": 500000.0, "adjust": "qfq",
        "engine_overrides": {"cost": {"commission_bps": 1.2}},
    })
    assert second.status_code == 200, second.text
    compare = client.post("/backtests/compare", json={
        "backtest_ids": [backtest_id, second.json()["backtest_id"]],
    })
    assert compare.status_code == 200, compare.text
    differences = {item["field"]: item["values"] for item in compare.json()["differences"]}
    second_id = second.json()["backtest_id"]
    assert differences["initial_cash"] == {backtest_id: 350000.0, second_id: 500000.0}
    assert differences["fee_policy"][backtest_id] != differences["fee_policy"][second_id]
    assert differences["source_fingerprint"][backtest_id] != differences["source_fingerprint"][second_id]
    assert differences["adjust"] == {backtest_id: "hfq", second_id: "qfq"}
    assert differences["price_source"] == {backtest_id: "fixture-1", second_id: "fixture-2"}
    assert compare.json()["runs"][0]["provenance"]["price_source"] == "fixture-1"


def test_two_book_same_asset_api_analysis_matches_engine_lifecycles(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import pandas as pd
    from fastapi.testclient import TestClient

    from app.backtest import adapters
    from app.backtest.data import EngineData
    from app.core.config import PathSettings, Settings
    from app.main import create_app

    asset = "stock:600000.SH"
    bars = pd.DataFrame([
        {"trade_date": day, "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000}
        for day in ("20260102", "20260105", "20260106")
    ])
    monkeypatch.setattr(adapters, "prepare_engine_data", lambda _requirements, _scope, _settings, *, progress=None: EngineData(
        bars={asset: bars}, series={}, features={}, selections={}, provenance={"price_source": "fixture"},
    ))
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    source = '''from app.backtest.strategy import DecisionStrategy\nfrom app.backtest.data import DataRequirements\nfrom app.backtest.orders import BookSpec\n\nclass TwoBooks(DecisionStrategy):\n    key = "two-books-http"\n    label = "Two books"\n    default_params = {"close_b": False}\n    def requirements(self):\n        return DataRequirements(assets=("stock:600000.SH",), warmup_bars=0)\n    def books(self):\n        return (BookSpec("a", 0.5), BookSpec("b", 0.5))\n    def on_start(self, ctx):\n        ctx.target_weights({"stock:600000.SH": 1.0}, book_id="a")\n        ctx.target_weights({"stock:600000.SH": 1.0}, book_id="b")\n    def on_bar(self, ctx):\n        if ctx.trade_date == "20260102":\n            ctx.target_weights({}, book_id="a")\n        elif ctx.trade_date == "20260105" and self.param("close_b", False):\n            ctx.target_weights({}, book_id="b")\n'''
    engine_overrides = {
        "cost": {
            "commission_bps": 10,
            "fixed_fee": 0,
            "min_commission": 1,
            "stamp_duty_bps": 0,
            "lot_size": 1,
            "allow_fractional": True,
        }
    }
    client = TestClient(create_app(settings))

    open_response = client.post("/backtest/run", json={
        "strategy": {"source": source, "params": {"close_b": False}},
        "universe": [asset], "start_date": "20260102", "end_date": "20260106",
        "initial_cash": 2000.0, "adjust": "none",
        "engine_overrides": engine_overrides,
    })
    assert open_response.status_code == 200, open_response.text
    open_result = open_response.json()
    assert open_result["metrics"]["trade_count"] == 1
    assert open_result["trade_analysis"]["stats"]["closed_round_trips"] == 1
    assert open_result["trade_analysis"]["stats"]["open_position_count"] == 1
    assert open_result["trade_analysis"]["best_trade"]["book_id"] == "a"
    assert open_result["trade_analysis"]["open_positions"][0]["book_id"] == "b"
    assert open_result["payload"]["open_positions"][0]["book_id"] == "b"

    fills_by_book = {
        book_id: [trade for trade in open_result["trades"] if trade["book_id"] == book_id]
        for book_id in ("a", "b")
    }
    assert [trade["side"] for trade in fills_by_book["a"]] == ["buy", "sell"]
    assert [trade["side"] for trade in fills_by_book["b"]] == ["buy"]
    assert all(trade["asset"] == {"asset_type": "stock", "code": "600000.SH"}
               for rows in fills_by_book.values() for trade in rows)
    assert open_result["trade_analysis"]["best_trade"]["fee"] == round(
        sum(trade["fee"] for trade in fills_by_book["a"]), 2,
    )
    assert open_result["trade_analysis"]["open_positions"][0]["cost_basis"] == pytest.approx(
        fills_by_book["b"][0]["amount"] + fills_by_book["b"][0]["fee"],
    )
    assert fills_by_book["a"][-1]["cash_after"] > fills_by_book["a"][0]["cash_after"]
    assert fills_by_book["b"][-1]["cash_after"] == fills_by_book["b"][0]["cash_after"]

    closed_response = client.post("/backtest/run", json={
        "strategy": {"source": source, "params": {"close_b": True}},
        "universe": [asset], "start_date": "20260102", "end_date": "20260106",
        "initial_cash": 2000.0, "adjust": "none",
        "engine_overrides": engine_overrides,
    })
    assert closed_response.status_code == 200, closed_response.text
    closed_result = closed_response.json()
    assert closed_result["metrics"]["trade_count"] == 2
    assert closed_result["trade_analysis"]["stats"]["closed_round_trips"] == 2
    assert closed_result["trade_analysis"]["stats"]["open_position_count"] == 0
    assert {item["book_id"] for item in closed_result["trade_analysis"]["sample"]} == {"a", "b"}
    fees_by_book = {
        book_id: sum(trade["fee"] for trade in closed_result["trades"] if trade["book_id"] == book_id)
        for book_id in ("a", "b")
    }
    assert {
        item["book_id"]: item["fee"] for item in closed_result["trade_analysis"]["sample"]
    } == {book_id: round(fee, 2) for book_id, fee in fees_by_book.items()}


def test_real_b1_root_source_runs_through_http_prepare_and_single_engine_with_local_fixtures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import math

    from fastapi.testclient import TestClient

    from app.backtest import adapters
    from app.backtest.engine import BacktestEngine
    from app.backtest.runs import BacktestRunStore, BacktestRunStatus
    from app.core.config import PathSettings, Settings, get_settings
    from app.main import create_app
    from app.screener.b1_rules import pct_in_closed_interval

    fixture_settings = get_settings()
    settings = Settings(paths=PathSettings(
        data_dir=fixture_settings.paths.data_dir,
        result_dir=tmp_path / "results",
    ))
    prepare_calls = []
    engine_calls = []
    actual_prepare = adapters.prepare_engine_data
    actual_run = BacktestEngine.run

    def observe_prepare(requirements, scope, current_settings, *, progress=None):
        prepared = actual_prepare(requirements, scope, current_settings, progress=progress)
        prepare_calls.append((requirements, scope, prepared))
        return prepared

    def observe_run(self, strategy, data, scope, **kwargs):
        engine_calls.append((strategy, data, scope))
        return actual_run(self, strategy, data, scope, **kwargs)

    monkeypatch.setattr(adapters, "needs_worker", lambda requirements: False)  # observe in-process calls
    monkeypatch.setattr(adapters, "prepare_engine_data", observe_prepare)
    monkeypatch.setattr(BacktestEngine, "run", observe_run)
    codes = ["300394.SZ", "301280.SZ", "300354.SZ", "603967.SH", "002786.SZ", "300781.SZ"]
    with TestClient(create_app(settings)) as client:
        response = client.post("/backtest/run", json={
            "strategy": {"name": "b1-gate-v5", "params": {}},
            "universe": [f"stock:{code}" for code in codes],
            "start_date": "20240101",
            "end_date": "20261130",
            "initial_cash": 1_000_000.0,
            "adjust": "qfq",
        })

    assert response.status_code == 200, response.text
    assert len(prepare_calls) == len(engine_calls) == 1
    requirements, prepared_scope, engine_data = prepare_calls[0]
    strategy, used_data, engine_scope = engine_calls[0]
    assert requirements.universe == "all_a"
    assert {asset.key for asset in prepared_scope.assets} == {f"stock:{code}" for code in codes}
    assert engine_scope == prepared_scope
    assert used_data is engine_data
    assert set(engine_data.bars) == {f"stock:{code}" for code in codes}
    assert set(engine_data.features) == {"st_status"}
    assert engine_data.bar_source is not None
    assert not any(item["kind"] == "daily_basic" for item in engine_data.provenance["input_identities"])
    assert not engine_data.selections["b1"].empty
    assert strategy.key == "b1-gate-v5"
    body = response.json()

    def day_text(value: object) -> str:
        return str(value).replace("-", "")[:8]

    trades = body["trades"]
    buys = [trade for trade in trades if trade["side"] == "buy"]
    sells = [trade for trade in trades if trade["side"] == "sell"]
    assert buys and sells, "the local six-stock fixture should exercise an actual B1 round trip"
    assert len(trades) == len(buys) + len(sells)
    assert body["metrics"]["trade_count"] >= 1
    assert all(trade["reason"] in {"b1_entry", "b1_readd"} for trade in buys)
    requested_codes = set(codes)
    assert all(trade["asset"]["code"] in requested_codes for trade in trades)

    candidate_pairs = {
        (day_text(row["trade_date"]), str(row["code"]))
        for row in engine_data.selections["b1"].to_dict("records")
    }
    sell_pairs = {
        (day_text(trade["trade_date"]), str(trade["asset"]["code"]))
        for trade in sells
    }
    assert all(
        (day_text(trade["trade_date"]), str(trade["asset"]["code"])) not in sell_pairs
        for trade in buys
    ), "an asset cannot be bought again on a date when it was sold"

    for trade in buys:
        code = str(trade["asset"]["code"])
        trade_date = day_text(trade["trade_date"])
        assert (trade_date, code) in candidate_pairs
        _, history = next(engine_data.bar_source.load([f"stock:{code}"]))
        history = history.loc[history["trade_date"].map(day_text) <= trade_date]
        history = history.sort_values("trade_date").reset_index(drop=True)
        assert not history.empty and day_text(history.iloc[-1]["trade_date"]) == trade_date
        assert len(history) >= 21, "a 20-session volume ratio needs 20 current and prior price observations"
        close_values = [float(value) for value in history["close"]]
        volume_values = [float(value) for value in history["volume"]]
        assert close_values[-1] > 0 and volume_values[-1] > 0
        daily_changes = [
            (close_values[index] / close_values[index - 1] - 1.0) * 100.0
            if close_values[index - 1] > 0 else float("nan")
            for index in range(1, len(close_values))
        ]
        assert pct_in_closed_interval(daily_changes[-1])

        # The B1 volume ratio averages only up/down bars over the latest 20 sessions.
        recent_changes = daily_changes[-20:]
        recent_volumes = volume_values[-20:]
        up_volumes = [
            volume for change, volume in zip(recent_changes, recent_volumes)
            if change > 0 and math.isfinite(change) and math.isfinite(volume)
        ]
        down_volumes = [
            volume for change, volume in zip(recent_changes, recent_volumes)
            if change < 0 and math.isfinite(change) and math.isfinite(volume)
        ]
        assert len(up_volumes) >= 3 and len(down_volumes) >= 3
        assert sum(up_volumes) / len(up_volumes) >= 1.5 * sum(down_volumes) / len(down_volumes)

    assert body["payload"]["engine"] == "single"
    assert body["payload"]["open_positions"] == []
    trade_stats = body["trade_analysis"]["stats"]
    assert trade_stats["fill_count"] == len(body["trades"])
    assert trade_stats["closed_round_trips"] == body["metrics"]["trade_count"]
    assert trade_stats["open_position_count"] == len(body["payload"]["open_positions"]) == 0
    record = BacktestRunStore(settings.paths.result_dir).get(body["backtest_id"])
    assert record.status is BacktestRunStatus.SUCCESS
    assert record.result["trades"] == body["trades"]
    with TestClient(create_app(settings)) as client:
        inspection = client.post(f"/backtests/{body['backtest_id']}/replay", json={"check_only": True})
        assert inspection.status_code == 200, inspection.text
        assert inspection.json()["replayable"] is True
        assert inspection.json()["exact_available"] is False
        assert "allow_data_change" in inspection.json()["required_permissions"]
        blocked = client.post(f"/backtests/{body['backtest_id']}/replay", json={})
        assert blocked.status_code == 409
        assert "allow_data_change" in blocked.json()["detail"]["required_permissions"]

def test_named_run_compiles_the_source_text_captured_for_its_snapshot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hashlib import sha256

    from fastapi.testclient import TestClient

    from app.backtest import adapters
    from app.backtest.data import EngineData
    from app.backtest.engine import BacktestEngine
    from app.backtest.runs import BacktestRunStore
    from app.core.config import PathSettings, Settings
    from app.main import create_app
    from app.strategy_runtime import loader

    source_a = '''from app.backtest.strategy import DecisionStrategy
from app.backtest.data import DataRequirements

class Capture(DecisionStrategy):
    key = "race-source"
    label = "Capture A"
    revision_marker = "A"
    default_params = {"marker": "A"}
    def requirements(self):
        return DataRequirements(assets=("stock:600000.SH",), warmup_bars=0)
    def on_bar(self, ctx):
        pass
'''
    source_b = source_a.replace('"Capture A"', '"Capture B"').replace('revision_marker = "A"', 'revision_marker = "B"').replace('"marker": "A"', '"marker": "B"')
    strategy_dir = tmp_path / "strategies"
    strategy_dir.mkdir()
    source_path = strategy_dir / "race-source.py"
    source_path.write_text(source_a, encoding="utf-8")
    monkeypatch.setattr(loader, "STRATEGY_DIR", strategy_dir)

    original_read = loader.read_source
    captured = []

    def read_then_replace(name, **kwargs):
        source = original_read(name, **kwargs)
        captured.append(source)
        if len(captured) == 1:
            source_path.write_text(source_b, encoding="utf-8")
        return source

    monkeypatch.setattr(loader, "read_source", read_then_replace)
    executed = []
    monkeypatch.setattr(adapters, "prepare_engine_data", lambda *_args, progress=None: EngineData(
        bars={}, series={}, features={}, selections={}, provenance={},
    ))
    monkeypatch.setattr(BacktestEngine, "run", lambda _self, strategy, *_args, **_kwargs: (
        executed.append(strategy.__class__.revision_marker) or _Result(strategy.key)
    ))
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    with TestClient(create_app(settings)) as client:
        response = client.post("/backtest/run", json={
            "strategy": {"name": "race-source", "params": {}},
            "universe": ["stock:600000.SH"],
            "start_date": "20260102",
            "end_date": "20260105",
            "initial_cash": 1000.0,
            "adjust": "none",
        })

    assert response.status_code == 200, response.text
    assert executed == ["A"]
    assert captured == [source_a]
    run = BacktestRunStore(settings.paths.result_dir).get(response.json()["backtest_id"])
    expected_hash = sha256(source_a.encode("utf-8")).hexdigest()
    assert run.request_snapshot["strategy"]["source_hash"] == expected_hash
    frozen = settings.paths.result_dir / "snapshots" / "sources" / f"{expected_hash}.py"
    assert frozen.read_text(encoding="utf-8") == source_a



def test_replay_executes_the_checked_source_even_if_the_file_changes_after_capture(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hashlib import sha256

    import pandas as pd
    from fastapi.testclient import TestClient

    from app.backtest import adapters, replay as replay_module
    from app.backtest.data import EngineData
    from app.backtest.runs import BacktestRunStore
    from app.core.config import PathSettings, Settings
    from app.main import create_app
    from app.strategy_runtime import loader

    source_a = '''from app.backtest.strategy import DecisionStrategy
from app.backtest.data import DataRequirements

class Capture(DecisionStrategy):
    key = "race-replay"
    label = "Capture A"
    target_weight = 1.0
    default_params = {}
    def requirements(self):
        return DataRequirements(assets=("stock:600000.SH",), warmup_bars=0)
    def on_bar(self, ctx):
        if ctx.trade_date == "20260102":
            ctx.target_weights({"stock:600000.SH": self.target_weight})
'''
    source_b = source_a.replace("target_weight = 1.0", "target_weight = 0.5")
    strategy_dir = tmp_path / "strategies"
    strategy_dir.mkdir()
    source_path = strategy_dir / "race-replay.py"
    source_path.write_text(source_a, encoding="utf-8")
    monkeypatch.setattr(loader, "STRATEGY_DIR", strategy_dir)
    asset = "stock:600000.SH"
    bars = pd.DataFrame([
        {"trade_date": day, "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 100000}
        for day in ("20260102", "20260105", "20260106")
    ])
    monkeypatch.setattr(adapters, "prepare_engine_data", lambda *_args, progress=None: EngineData(
        bars={asset: bars}, series={}, features={}, selections={}, provenance={},
    ))
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    with TestClient(create_app(settings)) as client:
        original = client.post("/backtest/run", json={
            "strategy": {"name": "race-replay", "params": {}},
            "universe": [asset],
            "start_date": "20260102",
            "end_date": "20260106",
            "initial_cash": 10000.0,
            "adjust": "none",
        })
        assert original.status_code == 200, original.text
        original_id = original.json()["backtest_id"]
        original_buy = [trade for trade in original.json()["trades"] if trade["side"] == "buy"]
        assert len(original_buy) == 1

        original_read = replay_module.read_source
        captured = []

        def read_then_replace(name, **kwargs):
            source = original_read(name, **kwargs)
            captured.append(source)
            if len(captured) == 1:
                source_path.write_text(source_b, encoding="utf-8")
            return source

        monkeypatch.setattr(replay_module, "read_source", read_then_replace)
        replay = client.post(f"/backtests/{original_id}/replay", json={
            "allow_data_change": True,
            "allow_source_change": False,
        })

    assert replay.status_code == 200, replay.text
    assert captured == [source_a]
    assert replay.json()["result"]["trades"] == original.json()["trades"]
    replay_id = replay.json()["backtest_id"]
    rerun = BacktestRunStore(settings.paths.result_dir).get(replay_id)
    expected_hash = sha256(source_a.encode("utf-8")).hexdigest()
    assert rerun.request_snapshot["strategy"]["source_hash"] == expected_hash
    assert rerun.request_snapshot["lineage"]["accepted_changes"]["source"] is False
    assert all(item["component"] != "source" for item in rerun.request_snapshot["lineage"]["drift"])
    frozen = settings.paths.result_dir / "snapshots" / "sources" / f"{expected_hash}.py"
    assert frozen.read_text(encoding="utf-8") == source_a



def test_replay_requires_source_permission_and_records_the_source_it_runs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hashlib import sha256

    import pandas as pd
    from fastapi.testclient import TestClient

    from app.backtest import adapters
    from app.backtest.data import EngineData
    from app.backtest.runs import BacktestRunStore
    from app.core.config import PathSettings, Settings
    from app.main import create_app
    from app.strategy_runtime import loader

    source_a = '''from app.backtest.strategy import DecisionStrategy
from app.backtest.data import DataRequirements

class Capture(DecisionStrategy):
    key = "permission-replay"
    label = "Capture A"
    target_weight = 1.0
    default_params = {}
    def requirements(self):
        return DataRequirements(assets=("stock:600000.SH",), warmup_bars=0)
    def on_bar(self, ctx):
        if ctx.trade_date == "20260102":
            ctx.target_weights({"stock:600000.SH": self.target_weight})
'''
    source_b = source_a.replace("target_weight = 1.0", "target_weight = 0.5")
    strategy_dir = tmp_path / "strategies"
    strategy_dir.mkdir()
    source_path = strategy_dir / "permission-replay.py"
    source_path.write_text(source_a, encoding="utf-8")
    monkeypatch.setattr(loader, "STRATEGY_DIR", strategy_dir)
    asset = "stock:600000.SH"
    bars = pd.DataFrame([
        {"trade_date": day, "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 100000}
        for day in ("20260102", "20260105", "20260106")
    ])
    monkeypatch.setattr(adapters, "prepare_engine_data", lambda *_args, progress=None: EngineData(
        bars={asset: bars}, series={}, features={}, selections={}, provenance={},
    ))
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))

    with TestClient(create_app(settings)) as client:
        original = client.post("/backtest/run", json={
            "strategy": {"name": "permission-replay", "params": {}},
            "universe": [asset],
            "start_date": "20260102",
            "end_date": "20260106",
            "initial_cash": 10000.0,
            "adjust": "none",
        })
        assert original.status_code == 200, original.text
        original_trades = original.json()["trades"]
        original_buys = [trade for trade in original_trades if trade["side"] == "buy"]
        assert len(original_buys) == 1

        source_path.write_text(source_b, encoding="utf-8")
        blocked = client.post(f"/backtests/{original.json()['backtest_id']}/replay", json={
            "allow_data_change": True,
            "allow_source_change": False,
        })
        assert blocked.status_code == 409, blocked.text
        assert "allow_source_change" in blocked.json()["detail"]["required_permissions"]
        authorized = client.post(f"/backtests/{original.json()['backtest_id']}/replay", json={
            "allow_data_change": True,
            "allow_source_change": True,
        })

    assert authorized.status_code == 200, authorized.text
    authorized_trades = authorized.json()["result"]["trades"]
    authorized_buys = [trade for trade in authorized_trades if trade["side"] == "buy"]
    assert len(authorized_buys) == 1
    assert authorized_buys[0]["quantity"] < original_buys[0]["quantity"]
    rerun_id = authorized.json()["backtest_id"]
    rerun = BacktestRunStore(settings.paths.result_dir).get(rerun_id)
    source_a_hash = sha256(source_a.encode("utf-8")).hexdigest()
    source_b_hash = sha256(source_b.encode("utf-8")).hexdigest()
    assert rerun.request_snapshot["strategy"]["source_hash"] == source_b_hash
    lineage = rerun.request_snapshot["lineage"]
    assert lineage["source_backtest_id"] == original.json()["backtest_id"]
    assert lineage["accepted_changes"] == {"data": True, "source": True}
    source_drift = [item for item in lineage["drift"] if item["component"] == "source"]
    assert source_drift == [{
        "component": "source",
        "identity": "source_hash",
        "expected": source_a_hash,
        "actual": source_b_hash,
        "reason": "fingerprint_changed",
    }]


def test_saved_request_and_engine_result_share_the_schema_two_policy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.backtest import adapters
    from app.backtest.data import EngineData
    from app.backtest.engine import BacktestEngine
    from app.backtest.costs import DEFAULT_COST
    from app.backtest.orders import ExecutionPolicy, serialize_execution_policy

    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    service = BacktestExecutionService(settings, TaskService(settings.paths.result_dir))
    policy = ExecutionPolicy(cost=DEFAULT_COST, settlement="T1", terminal="liquidate")
    serialized_policy = serialize_execution_policy(policy)
    observed: dict[str, object] = {}
    monkeypatch.setattr(adapters, "needs_worker", lambda requirements: False)  # observe in-process calls
    monkeypatch.setattr(
        adapters,
        "prepare_engine_data",
        lambda *_args, progress=None: EngineData(bars={}, series={}, features={}, selections={}, provenance={}),
        raising=False,
    )

    class ResultWithPolicy(_Result):
        def to_dict(self):
            result = super().to_dict()
            result["payload"]["execution_policy"] = observed["policy"]
            return result

    def run(self, strategy, data, scope, *, initial_cash=1_000_000.0, execution_policy=None, progress=None):
        observed["policy"] = serialize_execution_policy(execution_policy)
        return ResultWithPolicy(strategy.key)

    monkeypatch.setattr(BacktestEngine, "run", run)
    outcome = service.run(RunCommand(
        entry="unified",
        payload={
            "strategy": {"name": "b1-gate-v5", "params": {}},
            "execution_policy": serialized_policy,
            "universe": ["stock:300394.SZ"],
            "start_date": "20240102",
            "end_date": "20240105",
        },
        persist=True,
    ))

    saved = BacktestRunStore(settings.paths.result_dir).get(outcome.backtest_id)
    assert saved.request_snapshot["policy"]["value"] == observed["policy"]
    assert observed["policy"] == serialized_policy
    assert outcome.payload["payload"]["execution_policy"] == observed["policy"]
    assert outcome.payload["payload"]["execution_policy"]["schema_version"] == 2

def test_unified_request_deserializes_explicit_schema_two_policy_strictly() -> None:
    from app.backtest.adapters import _unified_request
    from app.backtest.costs import DEFAULT_COST
    from app.backtest.orders import ExecutionPolicy, serialize_execution_policy

    policy = ExecutionPolicy(cost=DEFAULT_COST, settlement="T1", insufficient_cash="reject", terminal="liquidate")
    serialized = serialize_execution_policy(policy)
    request = _unified_request({
        "strategy": {"name": "b1-gate-v5", "params": {}},
        "execution_policy": serialized,
    })

    assert request.execution_policy == policy
    with pytest.raises(ValueError, match="unknown execution policy field"):
        _unified_request({
            "strategy": {"name": "b1-gate-v5", "params": {}},
            "execution_policy": {**serialized, "unexpected": True},
        })


def test_http_missing_user_selected_daily_data_returns_bad_request(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from app.core.config import PathSettings, Settings
    from app.main import create_app

    source = '''from app.backtest.strategy import DecisionStrategy
from app.backtest.data import DataRequirements

class MissingBars(DecisionStrategy):
    key = "missing-bars-http"
    label = "Missing bars HTTP"
    def requirements(self):
        return DataRequirements()
    def on_bar(self, ctx):
        pass
'''
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))

    response = TestClient(create_app(settings)).post("/backtest/run", json={
        "strategy": {"source": source, "params": {}},
        "universe": ["stock:999999.SZ"],
        "start_date": "20240102",
        "end_date": "20241231",
        "persist": False,
    })

    assert response.status_code == 400, response.text
    assert "No local market data" in response.json()["detail"]
    assert "stock:999999.SZ" in response.json()["detail"]


def test_explicit_policy_override_does_not_call_strategy_default_policy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.backtest import adapters
    from app.backtest.data import EngineData
    from app.backtest.engine import BacktestEngine
    from app.backtest.costs import DEFAULT_COST
    from app.backtest.orders import ExecutionPolicy, serialize_execution_policy

    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    service = BacktestExecutionService(settings, TaskService(settings.paths.result_dir))
    selected_policy = serialize_execution_policy(ExecutionPolicy(cost=DEFAULT_COST, settlement="T1"))
    observed: dict[str, object] = {}
    source = '''from app.backtest.strategy import DecisionStrategy
from app.backtest.data import DataRequirements

class InlineOverride(DecisionStrategy):
    key = "inline-override"
    label = "Inline override"
    def requirements(self):
        return DataRequirements()
    def on_bar(self, ctx):
        pass
'''
    from app.backtest import run_settings

    monkeypatch.setattr(
        run_settings,
        "load_default_environment",
        lambda _settings: (_ for _ in ()).throw(AssertionError("explicit policy must bypass global defaults")),
    )
    monkeypatch.setattr(
        adapters,
        "prepare_engine_data",
        lambda *_args, progress=None: EngineData(bars={}, series={}, features={}, selections={}, provenance={}),
        raising=False,
    )

    def run(self, strategy, data, scope, *, initial_cash=1_000_000.0, execution_policy=None, progress=None):
        observed["strategy"] = strategy.key
        observed["policy"] = serialize_execution_policy(execution_policy)
        return _Result(strategy.key)

    monkeypatch.setattr(BacktestEngine, "run", run)
    outcome = service.run(RunCommand(
        entry="unified",
        payload={
            "strategy": {"source": source, "params": {}},
            "execution_policy": selected_policy,
            "universe": ["stock:300394.SZ"],
            "start_date": "20240102",
            "end_date": "20240105",
        },
        persist=True,
    ))

    saved = BacktestRunStore(settings.paths.result_dir).get(outcome.backtest_id)
    assert observed["strategy"] == "inline-override"
    assert observed["policy"] == selected_policy
    assert saved.request_snapshot["policy"]["value"] == selected_policy


def test_real_engine_policy_and_same_phase_fills_survive_two_replays(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import pandas as pd

    from app.backtest import adapters
    from app.backtest.commands import RunCommand
    from app.backtest.data import EngineData
    from app.backtest.costs import TradeCost
    from app.backtest.execution import BacktestExecutionService
    from app.backtest.orders import ExecutionPolicy, serialize_execution_policy
    from app.backtest.replay import ReplayService
    from app.backtest.runs import BacktestRunStore
    from app.strategy_runtime import loader

    asset = "stock:600000.SH"
    bars = pd.DataFrame([
        {"trade_date": "20260102", "open": 10.0, "high": 11.0, "low": 9.5, "close": 10.5, "volume": 10000},
        {"trade_date": "20260105", "open": 11.0, "high": 14.0, "low": 10.5, "close": 13.0, "volume": 10000},
        {"trade_date": "20260106", "open": 13.0, "high": 13.5, "low": 12.5, "close": 13.0, "volume": 10000},
    ])
    monkeypatch.setattr(adapters, "prepare_engine_data", lambda *_args, progress=None: EngineData(
        bars={asset: bars}, series={}, features={}, selections={}, provenance={"fixture": "phase-proof"},
    ))
    strategy_dir = tmp_path / "strategies"
    strategy_dir.mkdir()
    source = '''from app.backtest.strategy import DecisionStrategy
from app.backtest.data import DataRequirements

class PhaseProof(DecisionStrategy):
    key = "phase-proof"
    label = "Phase proof"
    def requirements(self):
        return DataRequirements(assets=("stock:600000.SH",), warmup_bars=0)
    def on_open(self, ctx):
        if ctx.trade_date == "20260102":
            ctx.buy("stock:600000.SH", quantity=100, reason="open-entry", timing="same_open", tif="DAY")
    def on_close(self, ctx):
        if ctx.trade_date == "20260105":
            ctx.sell("stock:600000.SH", quantity=100, reason="close-exit", timing="same_close", tif="DAY")
'''
    (strategy_dir / "phase-proof.py").write_text(source, encoding="utf-8")
    monkeypatch.setattr(loader, "STRATEGY_DIR", strategy_dir)

    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    tasks = TaskService(settings.paths.result_dir)
    service = BacktestExecutionService(settings, tasks)
    replay = ReplayService(settings, tasks, execution_service=service)
    policy = serialize_execution_policy(ExecutionPolicy(
        cost=TradeCost(
            commission_bps=0,
            min_commission=0,
            stamp_duty_bps=0,
            slippage_bps=0,
            lot_size=1,
            allow_fractional=True,
        ),
        settlement="T1",
    ))
    outcome = service.run(RunCommand(
        entry="unified",
        payload={
            "strategy": {"name": "phase-proof", "params": {}},
            "execution_policy": policy,
            "universe": [asset],
            "start_date": "20260102",
            "end_date": "20260106",
            "initial_cash": 10000.0,
            "adjust": "none",
        },
        persist=True,
    ))

    def assert_policy_and_phases(backtest_id: str, result: dict[str, object]) -> None:
        saved = BacktestRunStore(settings.paths.result_dir).get(backtest_id)
        assert saved.request_snapshot["policy"]["value"] == result["payload"]["execution_policy"] == policy
        orders = result["payload"]["orders"]
        assert [(item["side"], item["timing"], item["status"]) for item in orders] == [
            ("buy", "same_open", "filled"),
            ("sell", "same_close", "filled"),
        ]
        assert [(trade["trade_date"], trade["side"], trade["price"]) for trade in result["trades"]] == [
            ("20260102", "buy", 10.0),
            ("20260105", "sell", 13.0),
        ]
        assert [item["updated_at"]["phase"] for item in orders] == ["open", "close"]

    assert_policy_and_phases(outcome.backtest_id, outcome.payload)
    first = replay.run(outcome.backtest_id, allow_data_change=True)
    assert_policy_and_phases(first["backtest_id"], first["result"])
    second = replay.run(first["backtest_id"], allow_data_change=True)
    assert_policy_and_phases(second["backtest_id"], second["result"])


@pytest.mark.parametrize(
    ("change", "expected_code", "expected_actual", "expected_reason"),
    [
        ("model_version", "execution_policy_model_unsupported", "unsupported_model_version", "model_version_unsupported"),
        ("model_id", "execution_policy_model_unsupported", "unknown_model_id", "model_id_unsupported"),
        ("cost_type", "execution_policy_invalid", "invalid_schema_2_policy", "policy_schema_2_invalid"),
    ],
)
def test_invalid_schema_two_history_policy_returns_specific_inspect_and_run_drift(
    tmp_path: Path,
    change: str,
    expected_code: str,
    expected_actual: str,
    expected_reason: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.backtest.costs import DEFAULT_COST
    from app.backtest.orders import ExecutionPolicy, serialize_execution_policy
    from app.backtest.replay import ReplayService
    from app.backtest.results import HistoryError
    from app.backtest.runs import BacktestRunStatus

    policy = serialize_execution_policy(ExecutionPolicy(cost=DEFAULT_COST))
    if change == "model_version":
        policy["model_version"] = 99
    elif change == "model_id":
        policy["model_id"] = "removed_model"
    else:
        policy["cost"] = None
    record = SimpleNamespace(
        backtest_id=f"invalid-policy-{change}",
        request_snapshot={
            "engine": {"identity": "app.backtest.engine.BacktestEngine"},
            "policy": {"value": policy, "hash": "b" * 64},
        },
        status=BacktestRunStatus.SUCCESS,
        result={"metrics": {}},
    )
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    service = ReplayService(settings, TaskService(settings.paths.result_dir))
    monkeypatch.setattr(service, "_get_record", lambda _backtest_id: record)

    inspection = service.inspect(record.backtest_id)

    assert inspection["replayable"] is False
    assert inspection["exact_available"] is False
    assert inspection["reason_codes"] == [expected_code]
    assert inspection["drift"] == [{
        "component": "policy",
        "identity": "execution_policy",
        "expected": "b" * 64,
        "actual": expected_actual,
        "reason": expected_reason,
    }]
    with pytest.raises(HistoryError) as error:
        service.run(record.backtest_id)
    assert error.value.status_code == 410
    assert error.value.detail["code"] == expected_code
    assert error.value.detail["drift"] == inspection["drift"]
    if expected_code == "execution_policy_model_unsupported":
        assert "model" in error.value.detail["message"]
    else:
        assert "policy is invalid" in error.value.detail["message"]


def test_replay_payload_preserves_the_full_schema_two_policy() -> None:
    from app.backtest.replay import ReplayService
    from app.backtest.orders import ExecutionPolicy, serialize_execution_policy
    from app.backtest.costs import DEFAULT_COST

    serialized = serialize_execution_policy(ExecutionPolicy(cost=DEFAULT_COST, settlement="T1", terminal="liquidate"))
    snapshot = {
        "scope": {
            "assets": [{"asset_type": "stock", "code": "600000.SH"}],
            "start_date": "20240102",
            "end_date": "20240105",
            "adjust": "none",
        },
        "policy": {"value": serialized, "hash": "a" * 64},
        "strategy": {"params": {"mode": "flat"}},
        "capital": {"initial_cash": 10000.0},
    }

    payload = ReplayService._payload(snapshot, "b1-gate-v5", "class Replayed: pass")

    assert payload["execution_policy"] == serialized


def test_legacy_policy_history_is_readable_but_explicitly_nonexact(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import hashlib
    from types import SimpleNamespace

    from app.backtest import replay as replay_module
    from app.backtest.replay import ReplayService
    from app.backtest.results import HistoryError
    from app.backtest.runs import BacktestRunStatus

    source = "class ExistingStrategy: pass\n"
    monkeypatch.setattr(replay_module, "canonical_key", lambda key: key)
    monkeypatch.setattr(replay_module, "read_source", lambda key: source)
    monkeypatch.setattr(replay_module, "load_source", lambda *_args, **_kwargs: object())
    snapshot = {
        "engine": {"identity": "app.backtest.engine.BacktestEngine"},
        "strategy": {
            "key": "existing",
            "params": {},
            "source_hash": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        },
        "inputs": {"hash": "a" * 64},
        "policy": {"value": {"terminal": "mark"}, "hash": "b" * 64},
        "scope": {"assets": [{"asset_type": "stock", "code": "600000.SH"}], "adjust": "none"},
        "capital": {"initial_cash": 10000.0},
    }
    record = SimpleNamespace(
        backtest_id="legacy-policy",
        request_snapshot=snapshot,
        status=BacktestRunStatus.SUCCESS,
        result={"metrics": {}},
    )
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    service = ReplayService(settings, TaskService(settings.paths.result_dir))
    monkeypatch.setattr(service, "_get_record", lambda _backtest_id: record)

    inspection = service.inspect("legacy-policy")

    assert inspection["exact_available"] is False
    assert inspection["replayable"] is False
    assert "execution_policy_schema_unsupported" in inspection["reason_codes"]
    assert any(item["component"] == "policy" for item in inspection["drift"])

    with pytest.raises(HistoryError) as error:
        service.run("legacy-policy", allow_data_change=True)
    assert error.value.status_code == 410
    assert error.value.detail["code"] == "execution_policy_schema_unsupported"

@pytest.mark.parametrize(
    ("invalid_case", "expected_detail"),
    [
        ("unknown_field", "unknown execution policy field"),
        ("unknown_model_version", "unsupported execution model version"),
        ("price_slippage", "requires cost.slippage_bps=0"),
        ("invalid_cost_type", "execution policy cost must be a mapping"),
    ],
)
def test_http_rejects_invalid_execution_policies_as_client_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    invalid_case: str,
    expected_detail: str,
) -> None:
    from fastapi.testclient import TestClient

    from app.backtest import adapters
    from app.backtest.costs import DEFAULT_COST
    from app.backtest.orders import ExecutionPolicy, serialize_execution_policy
    from app.core.config import PathSettings, Settings
    from app.main import create_app

    policy = serialize_execution_policy(ExecutionPolicy(cost=DEFAULT_COST))
    if invalid_case == "unknown_field":
        policy["unexpected"] = True
    elif invalid_case == "unknown_model_version":
        policy["model_version"] = 2
    elif invalid_case == "price_slippage":
        policy["cost"] = {**policy["cost"], "slippage_bps": 1}
    elif invalid_case == "invalid_cost_type":
        policy["cost"] = "invalid"

    monkeypatch.setattr(
        adapters,
        "prepare_engine_data",
        lambda *_args, progress=None: pytest.fail("invalid policy must be rejected before preparing market data"),
    )
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    with TestClient(create_app(settings)) as client:
        response = client.post("/backtest/run", json={
            "strategy": {"name": "b1-gate-v5", "params": {}},
            "universe": ["stock:300394.SZ"],
            "execution_policy": policy,
            "persist": False,
        })

    assert response.status_code == 400, response.text
    assert expected_detail in response.json()["detail"]
@pytest.mark.parametrize(
    ("invalid_case", "expected_detail"),
    [
        ("unknown_field", "unknown execution policy field"),
        ("unknown_model_version", "unsupported execution model version"),
        ("price_slippage", "requires cost.slippage_bps=0"),
        ("invalid_cost_type", "execution policy cost must be a mapping"),
    ],
)
def test_http_rejects_invalid_execution_policies_as_client_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    invalid_case: str,
    expected_detail: str,
) -> None:
    from fastapi.testclient import TestClient

    from app.backtest import adapters
    from app.backtest.costs import DEFAULT_COST
    from app.backtest.orders import ExecutionPolicy, serialize_execution_policy
    from app.core.config import PathSettings, Settings
    from app.main import create_app

    policy = serialize_execution_policy(ExecutionPolicy(cost=DEFAULT_COST))
    if invalid_case == "unknown_field":
        policy["unexpected"] = True
    elif invalid_case == "unknown_model_version":
        policy["model_version"] = 2
    elif invalid_case == "price_slippage":
        policy["cost"] = {**policy["cost"], "slippage_bps": 1}
    elif invalid_case == "invalid_cost_type":
        policy["cost"] = "invalid"

    monkeypatch.setattr(
        adapters,
        "prepare_engine_data",
        lambda *_args, progress=None: pytest.fail("invalid policy must be rejected before preparing market data"),
    )
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    with TestClient(create_app(settings)) as client:
        response = client.post("/backtest/run", json={
            "strategy": {"name": "b1-gate-v5", "params": {}},
            "universe": ["stock:300394.SZ"],
            "execution_policy": policy,
            "persist": False,
        })

    assert response.status_code == 400, response.text
    assert expected_detail in response.json()["detail"]
