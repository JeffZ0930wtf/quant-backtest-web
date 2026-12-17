"""Resolve a unified backtest request without loading market data or running it."""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Mapping

from app.backtest.costs import TradeCost
from app.backtest.data import DataRequirements
from app.backtest.environment import (
    EngineEnvironment,
    compose_execution_policy,
    environment_from_policy,
    load_default_environment,
)
from app.backtest.orders import (
    ExecutionPolicy,
    deserialize_execution_policy,
    serialize_execution_policy,
)
from app.backtest.strategy import DecisionStrategy
from app.core.config import Settings
from app.market.scope import AdjustMode, AssetRef, AssetType, MarketScope
from app.strategy_runtime import loader


_ENGINE_OVERRIDE_FIELDS = {
    "fee_schedule",
    "insufficient_cash",
    "settlement",
    "missing_bar",
    "zero_volume",
    "missing_volume",
    "terminal",
}
_COST_OVERRIDE_FIELDS = {
    "commission_bps",
    "fixed_fee",
    "min_commission",
    "stamp_duty_bps",
    "lot_size",
    "allow_fractional",
}


class ExpectedSourceChanged(ValueError):
    """The strategy source changed after the latest settings preview."""


@dataclass(frozen=True)
class StrategyReference:
    name: str | None
    source: str | None
    params: dict[str, Any]
    universe: list[str]


@dataclass(frozen=True)
class UnifiedRunRequest:
    strategy: StrategyReference
    universe: list[str]
    start_date: str | None
    end_date: str | None
    initial_cash: float
    adjust: AdjustMode
    execution_policy: ExecutionPolicy | None = None
    engine_overrides: dict[str, Any] | None = None
    expected_source_hash: str | None = None


@dataclass(frozen=True)
class ResolvedRunSettings:
    key: str
    label: str
    source: str
    source_hash: str
    strategy: DecisionStrategy
    requirements: DataRequirements
    scope: MarketScope
    execution_policy: ExecutionPolicy
    policy_value: dict[str, Any]
    request: dict[str, Any]
    notices: list[dict[str, Any]]

    def preview(self) -> dict[str, Any]:
        preview = {
            "request": self.request,
            "strategy": {
                "key": self.key,
                "label": self.label,
                "source_hash": self.source_hash,
            },
            "requirements": {
                "universe": self.requirements.universe,
                "assets": list(self.requirements.assets),
            },
            "execution_policy": self.policy_value,
        }
        if self.notices:
            preview["notices"] = self.notices
        return preview

    def frozen_payload(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        frozen = dict(payload)
        frozen.pop("engine_overrides", None)
        frozen.pop("expected_source_hash", None)
        strategy_universe = list(self.request["universe"])
        frozen["strategy"] = {
            "name": self.key,
            "source": self.source,
            "params": dict(self.strategy.params),
            "universe": strategy_universe,
        }
        frozen.update({
            "universe": strategy_universe,
            "start_date": self.scope.start_date,
            "end_date": self.scope.end_date,
            "initial_cash": float(self.request["initial_cash"]),
            "adjust": self.scope.adjust.value,
            "execution_policy": self.policy_value,
        })
        return frozen


def prepare_run_settings(payload: Mapping[str, Any], settings: Settings) -> ResolvedRunSettings:
    """Resolve source, effective params, scope and execution policy in one place."""
    body = _unified_request(payload)
    if body.strategy.source is not None:
        source = loader.freeze_source(body.strategy.source)
        validation = loader.validate_source(source)
        key = validation["key"]
        requested_name = body.strategy.name
        if requested_name:
            requested_key = loader.ALIASES.get(requested_name, requested_name)
            if requested_key != key:
                raise ValueError(f"Source declares {key}, requested strategy is {requested_name}")
    else:
        if not body.strategy.name:
            raise ValueError("strategy.name or strategy.source is required")
        key = loader.canonical_key(body.strategy.name)
        source = loader.freeze_source(loader.read_source(key))
        validation = loader.validate_source(source, key=key)

    source_hash = hashlib.sha256(source.encode("utf-8")).hexdigest()
    if body.expected_source_hash is not None and body.expected_source_hash != source_hash:
        raise ExpectedSourceChanged("The strategy source changed after preview")

    clean_params, notices = migrate_legacy_execution_params(
        body.strategy.params,
        validation["default_params"],
        key,
        complete_policy=body.execution_policy is not None,
    )
    strategy = loader.load_source(source, clean_params, key=key)
    requirements = strategy.requirements()
    if not isinstance(requirements, DataRequirements):
        raise TypeError("DecisionStrategy.requirements() must return DataRequirements")

    if requirements.pools or requirements.valuation_indices:
        from app.universe.catalog import describe

        data_dir = Path(settings.paths.data_dir)
        if not data_dir.is_absolute():
            data_dir = Path(settings.project_root) / data_dir
        notices.extend(describe(data_dir, requirements, body.end_date))

    policy = body.execution_policy
    if policy is None:
        environment = load_default_environment(settings)
        if body.engine_overrides is not None:
            environment = apply_engine_overrides(environment, body.engine_overrides)
        policy = compose_execution_policy(environment, strategy.books())
    else:
        environment_from_policy(policy)
        declared_books = strategy.books()
        if declared_books != policy.books:
            raise ValueError("strategy_books_changed: strategy books() do not match the saved execution policy books")
    assets = _scope_assets(body, requirements, settings)
    scope = MarketScope(
        assets=assets,
        start_date=body.start_date,
        end_date=body.end_date,
        adjust=body.adjust,
    )
    policy_value = serialize_execution_policy(policy)
    normalized_request = {
        "strategy": {
            "key": key,
            "name": key,
            "params": dict(strategy.params),
        },
        "universe": [asset.key for asset in scope.assets],
        "start_date": scope.start_date,
        "end_date": scope.end_date,
        "initial_cash": body.initial_cash,
        "adjust": scope.adjust.value,
        "execution_policy": policy_value,
    }
    return ResolvedRunSettings(
        key=key,
        label=str(validation.get("label", key)),
        source=source,
        source_hash=source_hash,
        strategy=strategy,
        requirements=requirements,
        scope=scope,
        execution_policy=policy,
        policy_value=policy_value,
        request=normalized_request,
        notices=notices,
    )


def apply_engine_overrides(environment: EngineEnvironment, overrides: Mapping[str, Any]) -> EngineEnvironment:
    """Apply only the engine-level fields exposed by the run settings contract."""
    if not isinstance(environment, EngineEnvironment):
        raise TypeError("environment must be an EngineEnvironment")
    if not isinstance(overrides, Mapping):
        raise ValueError("engine_overrides must be an object")
    unknown = set(overrides) - _ENGINE_OVERRIDE_FIELDS - {"cost"}
    if unknown:
        raise ValueError(f"Unsupported engine override: {', '.join(sorted(map(str, unknown)))}")

    cost_override = overrides.get("cost", {})
    if not isinstance(cost_override, Mapping):
        raise ValueError("engine_overrides.cost must be an object")
    unknown_cost = set(cost_override) - _COST_OVERRIDE_FIELDS
    if unknown_cost:
        raise ValueError(f"Unsupported engine cost override: {', '.join(sorted(map(str, unknown_cost)))}")

    cost_values = {
        "commission_bps": environment.cost.commission_bps,
        "fixed_fee": environment.cost.fixed_fee,
        "min_commission": environment.cost.min_commission,
        "stamp_duty_bps": environment.cost.stamp_duty_bps,
        "slippage_bps": environment.cost.slippage_bps,
        "lot_size": environment.cost.lot_size,
        "allow_fractional": environment.cost.allow_fractional,
    }
    for key in _COST_OVERRIDE_FIELDS:
        if key in cost_override:
            cost_values[key] = cost_override[key]
    if type(cost_values["lot_size"]) is not int or cost_values["lot_size"] <= 0:
        raise ValueError("engine_overrides.cost.lot_size must be a positive integer")
    if type(cost_values["allow_fractional"]) is not bool:
        raise ValueError("engine_overrides.cost.allow_fractional must be a boolean")
    cost = TradeCost(**cost_values)

    updates: dict[str, Any] = {"cost": cost}
    for key in _ENGINE_OVERRIDE_FIELDS - {"fee_schedule"}:
        if key in overrides:
            updates[key] = overrides[key]
    if "fee_schedule" in overrides:
        schedule = overrides["fee_schedule"]
        if not isinstance(schedule, (list, tuple)):
            raise ValueError("engine_overrides.fee_schedule must be a list")
        entries: list[tuple[Any, Any, Any]] = []
        for entry in schedule:
            if not isinstance(entry, Mapping) or set(entry) != {"effective_date", "buy_bps", "sell_bps"}:
                raise ValueError("fee schedule entries require effective_date, buy_bps and sell_bps")
            entries.append((entry["effective_date"], entry["buy_bps"], entry["sell_bps"]))
        updates["fee_schedule"] = tuple(entries)
    return replace(environment, **updates)


_LEGACY_EXECUTION_PARAMS = {
    "0AMV_multidx": ("cost_bps",),
    "b1-gate-v5": ("cost_bps", "cost_model"),
}


def migrate_legacy_execution_params(
    params: Mapping[str, Any],
    declared_params: Mapping[str, Any],
    strategy_key: str,
    *,
    complete_policy: bool,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Remove only known retired fee inputs when a complete saved policy exists."""
    cleaned = dict(params)
    legacy_fields = _LEGACY_EXECUTION_PARAMS.get(strategy_key, ())
    removed = [field for field in legacy_fields if field in cleaned and field not in declared_params]
    if not removed:
        return cleaned, []
    if not complete_policy:
        names = ", ".join(removed)
        raise ValueError(
            f"Retired execution parameters ({names}) are no longer accepted; use the engine environment. "
            "A complete execution_policy is required to migrate this historical request."
        )
    for field in removed:
        cleaned.pop(field, None)
    return cleaned, [{
        "code": "legacy_execution_params_removed",
        "fields": removed,
        "message": "已将旧费用参数移出策略，本次沿用历史记录保存的引擎配置。",
    }]


def _unified_request(payload: Mapping[str, Any]) -> UnifiedRunRequest:
    ref = payload.get("strategy")
    if not isinstance(ref, Mapping) or not (
        isinstance(ref.get("name"), str) or isinstance(ref.get("source"), str)
    ):
        raise ValueError("strategy.name or strategy.source is required")
    params = ref.get("params", {})
    strategy_universe = ref.get("universe", [])
    universe = payload.get("universe", [])
    if params is None:
        params = {}
    if strategy_universe is None:
        strategy_universe = []
    if universe is None:
        universe = []
    if not isinstance(params, Mapping) or not isinstance(strategy_universe, list) or not isinstance(universe, list):
        raise ValueError("strategy params and universe must be JSON objects and lists")
    try:
        adjust = AdjustMode(payload.get("adjust", AdjustMode.QFQ.value))
        initial_cash = float(payload.get("initial_cash", 1_000_000.0))
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid initial_cash or adjust mode") from exc
    if not math.isfinite(initial_cash) or initial_cash <= 0:
        raise ValueError("initial_cash must be positive and finite")

    raw_policy = payload.get("execution_policy")
    raw_overrides = payload.get("engine_overrides")
    if raw_policy is not None and raw_overrides is not None:
        raise ValueError("execution_policy and engine_overrides are mutually exclusive")
    execution_policy = None
    if raw_policy is not None:
        if not isinstance(raw_policy, Mapping):
            raise ValueError("execution_policy must be an object")
        try:
            execution_policy = deserialize_execution_policy(raw_policy)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid execution policy: {exc}") from exc
    if raw_overrides is not None and not isinstance(raw_overrides, Mapping):
        raise ValueError("engine_overrides must be an object")

    expected_hash = payload.get("expected_source_hash")
    if expected_hash is not None and (
        not isinstance(expected_hash, str) or len(expected_hash) != 64
        or any(char not in "0123456789abcdef" for char in expected_hash)
    ):
        raise ValueError("expected_source_hash must be a lowercase SHA-256 hash")
    return UnifiedRunRequest(
        strategy=StrategyReference(
            name=ref.get("name"),
            source=ref.get("source"),
            params=dict(params),
            universe=[str(item) for item in strategy_universe],
        ),
        universe=[str(item) for item in universe],
        start_date=payload.get("start_date"),
        end_date=payload.get("end_date"),
        initial_cash=initial_cash,
        adjust=adjust,
        execution_policy=execution_policy,
        engine_overrides=dict(raw_overrides) if raw_overrides is not None else None,
        expected_source_hash=expected_hash,
    )


def _scope_assets(body: UnifiedRunRequest, requirements: DataRequirements, settings: Settings) -> list[AssetRef]:
    requested = body.strategy.universe or body.universe
    declared = list(requirements.assets)
    if declared:
        requested = declared
    elif requirements.universe == "all_a" and not requested:
        requested = ["all:stock"]
    if not requested:
        raise ValueError(f"Strategy {requirements.universe} requires at least one local asset")
    assets: list[AssetRef] = []
    for item in requested:
        text = str(item).strip()
        if text.lower() in {"all", "all:stock", "all:etf", "all:index"}:
            assets.extend(_expand_local_assets(text, settings))
            continue
        assets.append(AssetRef.parse(text))
    unique: dict[str, AssetRef] = {asset.key: asset for asset in assets}
    if not unique:
        raise ValueError("universe has no locally available assets")
    return list(unique.values())


def _expand_local_assets(selector: str, settings: Settings) -> list[AssetRef]:
    data_dir = Path(settings.paths.data_dir)
    if not data_dir.is_absolute():
        data_dir = Path(settings.project_root) / data_dir
    kinds = {
        "all": ("stock", "etf", "index"),
        "all:stock": ("stock",),
        "all:etf": ("etf",),
        "all:index": ("index",),
    }
    assets: list[AssetRef] = []
    for kind in kinds[selector.lower()]:
        for path in sorted((data_dir / kind / "daily").glob("code=*/data.parquet")):
            code = path.parent.name.removeprefix("code=")
            if not code.endswith(".BJ"):
                assets.append(AssetRef(asset_type=AssetType(kind), code=code))
    return assets


__all__ = [
    "ExpectedSourceChanged",
    "ResolvedRunSettings",
    "StrategyReference",
    "UnifiedRunRequest",
    "apply_engine_overrides",
    "prepare_run_settings",
]
