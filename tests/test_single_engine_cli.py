from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from app.backtest.commands import RunCommand
from app.backtest.data import EngineData
from app.backtest.runs import BacktestRunStatus, BacktestRunStore
from app.core.config import PathSettings, Settings


class _Result:
    trades: list[object] = []

    def __init__(self, key: str) -> None:
        self.key = key

    def to_dict(self) -> dict[str, object]:
        return {
            "strategy_name": self.key,
            "payload": {"engine": "BacktestEngine"},
            "metrics": {"total_return": 0.0, "max_drawdown": 0.0, "trade_count": 0},
            "trades": [],
            "equity_curve": [],
        }


def test_strategy_cli_active_source_runs_once_in_shared_engine_and_persists(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import app.backtest.adapters as adapters
    import app.cli as cli_module
    from app.backtest.engine import BacktestEngine
    from app.cli import cli

    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    monkeypatch.setattr(cli_module, "get_settings", lambda: settings)
    prepare_calls = []
    engine_calls = []

    def prepare(requirements, scope, active_settings, *, progress=None):
        prepare_calls.append((requirements, scope, active_settings))
        return EngineData(bars={}, series={}, features={}, selections={}, provenance={})

    def run(self, strategy, data, scope, *, initial_cash=1_000_000.0, execution_policy=None, progress=None):
        options = {"initial_cash": initial_cash, "execution_policy": execution_policy}
        if progress is not None:
            options["progress"] = progress
        engine_calls.append((strategy, data, scope, options))
        return _Result(strategy.key)

    monkeypatch.setattr(adapters, "needs_worker", lambda requirements: False)  # observe in-process calls
    monkeypatch.setattr(adapters, "prepare_engine_data", prepare)
    monkeypatch.setattr(BacktestEngine, "run", run)

    result = CliRunner().invoke(
        cli,
        [
            "strategy", "run", "b1-gate-v5",
            "--asset", "stock:300394.SZ",
            "--start-date", "20240101",
            "--end-date", "20240105",
        ],
    )

    assert result.exit_code == 0, result.output
    body = json.loads(result.output)
    assert body["strategy_name"] == "b1-gate-v5"
    assert body["payload"]["engine"] == "BacktestEngine"
    assert len(prepare_calls) == len(engine_calls) == 1
    requirements, prepared_scope, received_settings = prepare_calls[0]
    strategy, engine_data, engine_scope, _options = engine_calls[0]
    assert requirements == strategy.requirements()
    assert received_settings is settings
    assert [asset.key for asset in prepared_scope.assets] == ["stock:300394.SZ"]
    assert engine_scope == prepared_scope
    assert engine_data.provenance == {}

    store = BacktestRunStore(settings.paths.result_dir)
    saved = store.get(body["backtest_id"])
    assert saved.status is BacktestRunStatus.SUCCESS
    assert saved.result["strategy_name"] == "b1-gate-v5"
    assert saved.request_snapshot["engine"]["identity"] == "app.backtest.engine.BacktestEngine"

def test_legacy_strategy_http_alias_for_active_source_uses_one_engine_call(
    tmp_path: Path,
    monkeypatch,
) -> None:
    from fastapi.testclient import TestClient
    import app.backtest.adapters as adapters
    from app.backtest.engine import BacktestEngine
    from app.main import create_app

    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    prepare_calls = []
    engine_calls = []

    def prepare(requirements, scope, active_settings, *, progress=None):
        prepare_calls.append((requirements, scope, active_settings))
        return EngineData(bars={}, series={}, features={}, selections={}, provenance={})

    def run(self, strategy, data, scope, *, initial_cash=1_000_000.0, execution_policy=None, progress=None):
        options = {"initial_cash": initial_cash, "execution_policy": execution_policy}
        if progress is not None:
            options["progress"] = progress
        engine_calls.append((strategy, data, scope, options))
        return _Result(strategy.key)

    monkeypatch.setattr(adapters, "needs_worker", lambda requirements: False)  # observe in-process calls
    monkeypatch.setattr(adapters, "prepare_engine_data", prepare)
    monkeypatch.setattr(BacktestEngine, "run", run)
    with TestClient(create_app(settings)) as client:
        response = client.post("/strategy/run", json={
            "strategy_name": "b1-gate-v5",
            "scope": {
                "assets": [{"asset_type": "stock", "code": "300394.SZ"}],
                "start_date": "20240101",
                "end_date": "20240105",
                "frequency": "daily",
                "adjust": "qfq",
            },
        })

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["strategy_name"] == "b1-gate-v5"
    assert body["payload"]["engine"] == "BacktestEngine"
    assert len(prepare_calls) == len(engine_calls) == 1
    requirements, prepared_scope, received_settings = prepare_calls[0]
    strategy, data, engine_scope, _options = engine_calls[0]
    assert requirements == strategy.requirements()
    assert received_settings is settings
    assert [asset.key for asset in prepared_scope.assets] == ["stock:300394.SZ"]
    assert engine_scope == prepared_scope
    assert data.provenance == {}
