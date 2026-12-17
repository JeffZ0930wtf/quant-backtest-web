from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from time import perf_counter
from typing import Any, Callable

from app.backtest.analysis import analyze_trades
from app.backtest.worker import needs_worker, run_worker
from app.backtest.data import DataRequirements, EngineData
from app.backtest.engine import BacktestEngine
from app.backtest.orders import ExecutionPolicy
from app.backtest.results_models import StrategyResult
from app.backtest.strategy import DecisionStrategy
from app.backtest.commands import ExecutionError
from app.core.config import Settings
from app.market.scope import MarketScope
from app.backtest.run_settings import (
    ResolvedRunSettings,
    StrategyReference,
    UnifiedRunRequest,
    _scope_assets,
    _unified_request,
    prepare_run_settings,
)
from app.strategy_runtime.snapshots import create_run_snapshot


BacktestOpener = Callable[[str, dict[str, Any], dict[str, Any]], Any]


@dataclass
class AdapterContext:
    settings: Settings
    persist: bool
    command_entry: str
    effective_entry: str
    request_snapshot: dict[str, Any]
    _open_backtest: BacktestOpener
    _update_request_snapshot: Callable[[dict[str, Any]], None] | None = None
    is_replay: bool = False
    prepared_settings: ResolvedRunSettings | None = None
    source_guard: dict[str, Any] | None = None
    source_guard_observation: dict[str, Any] | None = None
    _progress: Callable[[int, int | None, str], None] | None = None
    runtime_stats: dict[str, Any] | None = None

    def begin_backtest(
        self,
        strategy_name: str,
        scope: dict[str, Any],
        *,
        request_snapshot: dict[str, Any] | None = None,
    ) -> Any:
        snapshot = deepcopy(request_snapshot if request_snapshot is not None else self.request_snapshot)
        self.request_snapshot = snapshot
        return self._open_backtest(strategy_name, scope, snapshot)

    def update_request_snapshot(self, snapshot: dict[str, Any]) -> None:
        self.request_snapshot = deepcopy(snapshot)
        if self._update_request_snapshot is not None:
            self._update_request_snapshot(self.request_snapshot)

    def observe_market_data(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def observe_amv_input(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def report_progress(self, done: int, total: int | None, message: str) -> None:
        if self._progress is not None:
            self._progress(done, total, message)


def prepare_engine_data(
    requirements: DataRequirements,
    scope: MarketScope,
    settings: Settings,
    *,
    progress: Callable[[int, int | None, str], None] | None = None,
) -> EngineData:
    """Lazy import the B-owned local input preparation boundary."""
    from app.market.strategy_inputs import prepare_engine_data as prepare

    if progress is None:
        return prepare(requirements, scope, settings)
    return prepare(requirements, scope, settings, progress=progress)


def run_unified(
    context: AdapterContext,
    payload: dict[str, Any],
    *,
    configuration: Any | None = None,
) -> dict[str, Any]:
    if configuration is not None:
        raise ExecutionError(410, {"detail": "Saved configuration execution is retired; select an active strategy source"})
    prepared = context.prepared_settings or prepare_run_settings(payload, context.settings)
    snapshot = prepared_snapshot(prepared, context.settings)
    lineage = context.request_snapshot.get("lineage")
    if isinstance(lineage, dict):
        snapshot["lineage"] = lineage
    context.begin_backtest(prepared.key, snapshot["scope"], request_snapshot=snapshot)
    if needs_worker(prepared.requirements):
        return run_worker(context, prepared)
    return execute_prepared(context, prepared)


def prepared_snapshot(
    prepared: ResolvedRunSettings, settings: Settings, *,
    requirements: DataRequirements | None = None, provenance: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """One schema for queued, opened and fully resolved requests."""
    identities = (provenance or {}).get("input_identities", {})
    return create_run_snapshot(
        key=prepared.key,
        source=prepared.source,
        params=prepared.strategy.params,
        scope=prepared.scope.model_dump(mode="json"),
        requirements=asdict(requirements or prepared.requirements),
        policy=prepared.policy_value,
        data_provenance=provenance or {},
        input_identities=identities if isinstance(identities, (dict, list)) else {},
        helper_identities=_helper_identities(requirements) if requirements is not None else {},
        artifact_dir=Path(settings.paths.result_dir) / "snapshots",
        initial_cash=float(prepared.request["initial_cash"]),
        request=prepared.request,
    )


def execute_prepared(context: AdapterContext, prepared: ResolvedRunSettings) -> dict[str, Any]:
    """The same data, decision and execution path runs locally and in a bounded worker."""
    start = perf_counter()
    strategy = prepared.strategy
    scope = prepared.scope
    requirements = prepared.requirements
    lineage = context.request_snapshot.get("lineage")
    if isinstance(lineage, dict) and lineage.get("reference_versions"):
        requirements = replace(requirements, reference_versions=tuple(sorted(lineage["reference_versions"].items())))
    initial_cash = float(prepared.request["initial_cash"])
    progress = context.report_progress if context._progress is not None else None
    if progress is None:
        data = prepare_engine_data(requirements, scope, context.settings)
    else:
        data = prepare_engine_data(requirements, scope, context.settings, progress=progress)
    ready = perf_counter()
    provenance = data.provenance if isinstance(data.provenance, dict) else {}
    snapshot = prepared_snapshot(prepared, context.settings, requirements=requirements, provenance=provenance)
    if isinstance(lineage, dict):
        snapshot["lineage"] = lineage
    context.update_request_snapshot(snapshot)

    engine_options: dict[str, Any] = {
        "initial_cash": initial_cash,
        "execution_policy": prepared.execution_policy,
    }
    if progress is not None:
        engine_options["progress"] = progress
    engine = BacktestEngine()
    run_start = perf_counter()
    result = engine.run(strategy, data, scope, **engine_options)
    run_end = perf_counter()
    result_payload = result.to_dict()
    _enrich_result_payload(result_payload, scope)
    result_payload["trade_analysis"] = analyze_trades(result.trades)
    if context.runtime_stats is not None:
        context.runtime_stats.update(prepare_seconds=ready - start, engine_seconds=run_end - run_start,
                                     price_loads=engine.price_loads, price_cache_bytes=engine.price_budget)
    return result_payload


def run_legacy_strategy(
    context: AdapterContext,
    payload: dict[str, Any],
    *,
    configuration: Any | None = None,
) -> dict[str, Any]:
    scope = MarketScope.model_validate(payload["scope"])
    return run_unified(
        context,
        {
            "strategy": {
                "name": payload.get("strategy_name"),
                "params": payload.get("params") or {},
                "universe": [asset.key for asset in scope.assets],
            },
            "universe": [asset.key for asset in scope.assets],
            "start_date": scope.start_date,
            "end_date": scope.end_date,
            "initial_cash": float(payload.get("initial_cash", 1_000_000.0)),
            "adjust": scope.adjust.value,
        },
        configuration=configuration,
    )


def run_legacy_cli(
    context: AdapterContext,
    payload: dict[str, Any],
    *,
    configuration: Any | None = None,
) -> dict[str, Any]:
    return run_legacy_strategy(context, payload, configuration=configuration)


def run_portfolio(
    context: AdapterContext,
    payload: dict[str, Any],
    *,
    configuration: Any | None = None,
) -> dict[str, Any]:
    raise ExecutionError(410, {"detail": "Legacy portfolio execution is retired"})


def run_portfolio_rule(
    context: AdapterContext,
    payload: dict[str, Any],
    *,
    configuration: Any | None = None,
) -> dict[str, Any]:
    raise ExecutionError(410, {"detail": "Legacy portfolio-rule execution is retired"})


def _helper_identities(requirements: DataRequirements) -> dict[str, str]:
    identities: dict[str, str] = {}
    if requirements.selection == "b1":
        identities["b1_panel"] = "app.screener.b1_panel"
    if requirements.features or requirements.datasets:
        identities["strategy_inputs"] = "app.market.strategy_inputs"
    if requirements.series:
        identities["amv_series"] = "app.market.strategy_inputs"
    return identities


def _enrich_result_payload(payload: dict[str, Any], scope: MarketScope) -> None:
    nested = payload.get("payload")
    if not isinstance(nested, dict):
        nested = {}
        payload["payload"] = nested
    nested.setdefault("entry", "backtest/run")
    nested["universe"] = [asset.key for asset in scope.assets]


__all__ = [
    "AdapterContext",
    "StrategyReference",
    "UnifiedRunRequest",
    "prepare_engine_data",
    "run_unified",
    "run_legacy_strategy",
    "run_legacy_cli",
    "run_portfolio",
    "run_portfolio_rule",
]
