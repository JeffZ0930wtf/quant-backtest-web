"""Resolve an immutable saved strategy revision to a safe execution profile."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from app.strategy import loader
from app.strategy.catalog import (
    StrategyCatalog,
    UnknownStrategyError,
    capabilities_for_revision,
    engine_fingerprint_for,
)
from app.strategy.registry import get_strategy
from app.strategy.versions import (
    ConfigurationDriftError,
    ConfigurationNotFoundError,
    ConfigurationValidationError,
    StrategyRevision,
    StrategyVersionStore,
)


@dataclass(frozen=True)
class ResolvedStrategyConfiguration:
    configuration_id: str
    revision: str
    strategy_id: str
    execution_entry: str
    strategy_name: str
    params: dict[str, Any]
    universe: list[str]
    source: str | None
    source_fingerprint: str
    engine_fingerprint: str
    capabilities: dict[str, bool]
    drift: list[dict[str, str]]
    signal_blockers: list[dict[str, str]]

    def to_snapshot(self) -> dict[str, Any]:
        from app.strategy.catalog import _safe_parameters
        from app.strategy.catalog import _validated_universe

        return {
            "schema_version": 1,
            "configuration_id": self.configuration_id,
            "revision": self.revision,
            "strategy_id": self.strategy_id,
            "execution_entry": self.execution_entry,
            "strategy_name": self.strategy_name,
            "params": _safe_parameters(self.params),
            "universe": _validated_universe(self.universe),
            "source_fingerprint": self.source_fingerprint,
            "engine_fingerprint": self.engine_fingerprint,
            "capabilities": dict(self.capabilities),
            "signal_blockers": [dict(item) for item in self.signal_blockers],
            "drift": [dict(item) for item in self.drift],
        }


def resolve_strategy_configuration(
    configuration_id: str,
    revision: str | None = None,
    *,
    store: StrategyVersionStore | None = None,
    allow_source_drift: bool = False,
) -> ResolvedStrategyConfiguration:
    if not isinstance(allow_source_drift, bool):
        raise ConfigurationValidationError("allow_source_drift must be boolean")
    version_store = store or StrategyVersionStore()
    saved = version_store.get(configuration_id, revision)
    _validate_execution_metadata(saved)

    if saved.kind == "user":
        source = version_store.read_source(saved.configuration_id, saved.revision)
        try:
            strategy = loader.compile_strategy(source, key=saved.strategy_name, params=dict(saved.params))
            if getattr(strategy, "base", ""):
                strategy.validate_base()
        except (TypeError, ValueError) as exc:
            raise ConfigurationValidationError("Saved strategy source or parameters are invalid") from None
        current_source_fingerprint = saved.source_fingerprint
        try:
            current_engine_fingerprint = engine_fingerprint_for(
                saved.engine,
                base_strategy=saved.base_strategy,
            )
        except (UnknownStrategyError, OSError):
            current_engine_fingerprint = hashlib.sha256(b"missing execution dependency").hexdigest()
    else:
        source = None
        try:
            current = StrategyCatalog().get(saved.strategy_id)
            current_source_fingerprint = current.source_fingerprint
            current_engine_fingerprint = current.engine_fingerprint
        except (UnknownStrategyError, OSError):
            missing = hashlib.sha256(b"missing registered strategy").hexdigest()
            current_source_fingerprint = missing
            try:
                current_engine_fingerprint = engine_fingerprint_for(saved.engine)
            except (UnknownStrategyError, OSError):
                current_engine_fingerprint = missing

    drift: list[dict[str, str]] = []
    if saved.source_fingerprint != current_source_fingerprint:
        drift.append(
            {
                "component": "strategy_source",
                "expected": saved.source_fingerprint,
                "actual": current_source_fingerprint,
            }
        )
    if saved.engine_fingerprint != current_engine_fingerprint:
        drift.append(
            {
                "component": "execution_engine",
                "expected": saved.engine_fingerprint,
                "actual": current_engine_fingerprint,
            }
        )
    if drift and not allow_source_drift:
        raise ConfigurationDriftError(drift)

    capabilities, blockers = capabilities_for_revision(
        strategy_id=saved.strategy_id,
        kind=saved.kind,
        params=saved.params,
        engine=saved.engine,
        frozen_source_available=True,
    )
    if not capabilities.get("backtest", False):
        raise ConfigurationValidationError("Saved strategy configuration cannot be backtested")

    return ResolvedStrategyConfiguration(
        configuration_id=saved.configuration_id,
        revision=saved.revision,
        strategy_id=saved.strategy_id,
        execution_entry=saved.engine,
        strategy_name=saved.strategy_name,
        params=json.loads(json.dumps(saved.params, ensure_ascii=False, allow_nan=False)),
        universe=list(saved.universe),
        source=source,
        source_fingerprint=saved.source_fingerprint,
        engine_fingerprint=saved.engine_fingerprint,
        capabilities=capabilities,
        drift=drift,
        signal_blockers=blockers,
    )


def _validate_execution_metadata(saved: StrategyRevision) -> None:
    expected_engine = "portfolio_rule" if saved.kind == "portfolio" else "unified"
    if saved.engine != expected_engine or saved.strategy_name == "":
        raise ConfigurationValidationError("Saved strategy execution metadata is invalid")
    if ":" not in saved.strategy_id:
        raise ConfigurationValidationError("Saved strategy execution metadata is invalid")
    strategy_kind, key = saved.strategy_id.split(":", 1)
    if strategy_kind != saved.kind or key != saved.strategy_name:
        raise ConfigurationValidationError("Saved strategy execution metadata is invalid")
    if saved.kind not in {"builtin", "user", "portfolio"}:
        raise ConfigurationValidationError("Saved strategy execution metadata is invalid")
    if saved.kind == "builtin":
        try:
            get_strategy(saved.strategy_name, dict(saved.params))
        except (TypeError, ValueError):
            raise ConfigurationValidationError("Saved built-in strategy parameters are invalid") from None
    elif saved.kind == "portfolio":
        if saved.params or saved.universe_mode != "fixed":
            raise ConfigurationValidationError("Saved portfolio rule configuration is invalid")
