from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

from app.backtest.analysis import analyze_trades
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
    strategy = prepared.strategy
    key = prepared.key
    source = prepared.source
    requirements = prepared.requirements
    policy = prepared.execution_policy
    serialized_policy = prepared.policy_value
    scope = prepared.scope
    normalized_request = prepared.request
    initial_cash = float(normalized_request["initial_cash"])
    artifact_dir = Path(context.settings.paths.result_dir) / "snapshots"
    snapshot = create_run_snapshot(
        key=key,
        source=source,
        params=strategy.params,
        scope=scope.model_dump(mode="json"),
        requirements=asdict(requirements),
        policy=serialized_policy,
        data_provenance={},
        artifact_dir=artifact_dir,
        initial_cash=initial_cash,
        request=normalized_request,
    )
    lineage = context.request_snapshot.get("lineage")
    if isinstance(lineage, dict):
        snapshot["lineage"] = lineage
    context.begin_backtest(
        key,
        scope.model_dump(mode="json"),
        request_snapshot=snapshot,
    )

    progress = context.report_progress if context._progress is not None else None
    if progress is None:
        data = prepare_engine_data(requirements, scope, context.settings)
    else:
        data = prepare_engine_data(requirements, scope, context.settings, progress=progress)
    provenance = data.provenance if isinstance(data.provenance, dict) else {}
    input_identities = provenance.get("input_identities", {})
    snapshot = create_run_snapshot(
        key=key,
        source=source,
        params=strategy.params,
        scope=scope.model_dump(mode="json"),
        requirements=asdict(requirements),
        policy=serialized_policy,
        data_provenance=provenance,
        input_identities=input_identities if isinstance(input_identities, (dict, list)) else {},
        helper_identities=_helper_identities(requirements),
        engine_identity="app.backtest.engine.BacktestEngine",
        artifact_dir=artifact_dir,
        initial_cash=initial_cash,
        request=normalized_request,
    )
    if isinstance(lineage, dict):
        snapshot["lineage"] = lineage
    context.update_request_snapshot(snapshot)

    engine_options: dict[str, Any] = {
        "initial_cash": initial_cash,
        "execution_policy": policy,
    }
    if progress is not None:
        engine_options["progress"] = progress
    result = BacktestEngine().run(strategy, data, scope, **engine_options)
    result_payload = result.to_dict()
    _enrich_result_payload(result_payload, scope)
    result_payload["trade_analysis"] = analyze_trades(result.trades)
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
