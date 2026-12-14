from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.backtest.costs import TradeCost
from app.backtest.data import DataRequirements, EngineData
from app.backtest.engine import BacktestEngine
from app.backtest.environment import (
    BookSpec,
    compose_execution_policy,
    deserialize_environment,
    environment_from_policy,
    factory_default_environment,
    serialize_environment,
)
from app.backtest.orders import deserialize_execution_policy, serialize_execution_policy
from app.backtest.strategy import DecisionStrategy
from app.market.scope import AssetRef, MarketScope


ASSET = "stock:600000.SH"


def test_factory_environment_is_shared_and_has_no_books() -> None:
    environment = factory_default_environment()
    value = serialize_environment(environment)

    assert value["cost"] == {
        "commission_bps": 0.8,
        "fixed_fee": 5,
        "min_commission": 0,
        "stamp_duty_bps": 0,
        "slippage_bps": 0,
        "lot_size": 100,
        "allow_fractional": False,
    }
    assert value["settlement"] == "T1"
    assert value["fee_schedule"] == []
    assert "books" not in value
    assert "sdk_defaults" not in value


def test_environment_serialization_round_trips_and_rejects_unknown_fields() -> None:
    environment = factory_default_environment()

    assert deserialize_environment(serialize_environment(environment)) == environment
    with pytest.raises(ValueError, match="unknown engine environment field"):
        deserialize_environment({**serialize_environment(environment), "books": []})


def test_old_schema_v2_cost_without_fixed_fee_restores_as_zero() -> None:
    policy = compose_execution_policy(
        factory_default_environment(), (BookSpec("main", 1.0),)
    )
    legacy = serialize_execution_policy(policy)
    legacy["cost"].pop("fixed_fee")

    restored = deserialize_execution_policy(legacy)

    assert restored.cost.fixed_fee == 0
    assert restored.cost.min_commission == 0
    assert serialize_execution_policy(restored)["cost"]["fixed_fee"] == 0
    assert environment_from_policy(restored).cost.fixed_fee == 0


def test_invalid_existing_configuration_is_not_silently_replaced(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from app.backtest import environment
    from app.core.config import Settings

    path = tmp_path / "engine_environment.json"
    path.write_text(json.dumps({"not_an_environment": True}), encoding="utf-8")
    monkeypatch.setattr(environment, "environment_config_path", lambda _settings: path)

    from app.backtest.environment import load_default_environment

    with pytest.raises(ValueError, match="Invalid engine environment configuration"):
        load_default_environment(Settings())


def test_atomic_store_failure_preserves_existing_environment_bytes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from app.backtest import environment
    from app.core.config import Settings

    path = tmp_path / "config" / "engine_environment.json"
    path.parent.mkdir(parents=True)
    original = b'{"preserve":"these exact bytes"}\n'
    path.write_bytes(original)
    monkeypatch.setattr(environment, "environment_config_path", lambda _settings: path)

    def fail_replace(_source, _destination):
        raise OSError("injected replace failure")

    monkeypatch.setattr(environment.os, "replace", fail_replace)

    with pytest.raises(OSError, match="injected replace failure"):
        environment.save_default_environment(Settings(), factory_default_environment())

    assert path.read_bytes() == original
    assert list(path.parent.glob(".engine_environment.*.tmp")) == []


def test_settings_api_reads_factory_and_atomically_stores_valid_environment(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from fastapi.testclient import TestClient

    from app.backtest import environment
    from app.core.config import PathSettings, Settings
    from app.main import create_app

    config_path = tmp_path / "config" / "engine_environment.json"
    monkeypatch.setattr(environment, "environment_config_path", lambda _settings: config_path)
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    client = TestClient(create_app(settings))

    factory = client.get("/settings/engine-environment")
    assert factory.status_code == 200
    assert factory.json()["source"] == "factory"
    assert not config_path.exists()

    changed = serialize_environment(factory_default_environment())
    changed["cost"]["fixed_fee"] = 7
    saved = client.put("/settings/engine-environment", json={"environment": changed})
    assert saved.status_code == 200
    assert saved.json() == {"environment": changed, "source": "stored"}
    old_bytes = config_path.read_bytes()

    invalid = {**changed, "books": [{"book_id": "hidden", "weight": 1}]}
    rejected = client.put("/settings/engine-environment", json={"environment": invalid})

    assert rejected.status_code == 400
    assert config_path.read_bytes() == old_bytes
    assert client.get("/settings/engine-environment").json()["source"] == "stored"


def _engine_inputs(strategy: DecisionStrategy, policy=None) -> tuple[object, ...]:
    engine = BacktestEngine()
    data = EngineData(bars={}, series={}, features={}, selections={}, provenance={})
    scope = MarketScope(assets=[AssetRef.parse(ASSET)], start_date="20260102", end_date="20260102")
    kwargs = {} if policy is None else {"execution_policy": policy}
    return engine.run(strategy, data, scope, **kwargs)


class _NoOpStrategy(DecisionStrategy):
    key = "environment-no-op"
    label = "Environment no-op"

    def requirements(self):
        return DataRequirements(assets=(ASSET,), warmup_bars=0)

    def on_bar(self, ctx):
        pass


def test_direct_engine_requires_an_explicit_policy() -> None:
    with pytest.raises(ValueError, match="execution_policy is required"):
        _engine_inputs(_NoOpStrategy())


def test_direct_engine_rejects_legacy_policy_without_calling_it() -> None:
    calls = []

    class LegacyStrategy(_NoOpStrategy):
        def execution_policy(self):
            calls.append("called")
            raise AssertionError("the legacy policy method must not run")

    with pytest.raises(ValueError, match=r"execution_policy\(\) is no longer supported"):
        _engine_inputs(LegacyStrategy())
    assert calls == []


def test_direct_engine_rejects_books_that_disagree_with_the_saved_policy() -> None:
    class ChangedBooks(_NoOpStrategy):
        def books(self):
            return (BookSpec("other", 1.0),)

    policy = compose_execution_policy(
        factory_default_environment(), (BookSpec("main", 1.0),)
    )

    with pytest.raises(ValueError, match="strategy_books_changed"):
        _engine_inputs(ChangedBooks(), policy)
