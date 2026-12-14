from __future__ import annotations

import hashlib
import json
import re
from typing import Any
from urllib.parse import unquote

from app.backtest.runs import BacktestRunRecord, BacktestRunStore, run_dates
from app.core.config import Settings


_OPAQUE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z", re.ASCII)
_METRIC_ALIASES = {
    "start_value": ("initial_value", "initial_cash", "start_value"),
    "end_value": ("final_value", "end_value"),
    "total_return": ("total_return",),
    "max_drawdown": ("max_drawdown",),
}
_EXTENSION_KEYS = (
    "trade_analysis",
    "positions",
    "daily_selections",
    "asset_contributions",
    "best_asset",
    "worst_asset",
)


class HistoryError(Exception):
    def __init__(self, status_code: int, detail: dict[str, Any]) -> None:
        self.status_code = status_code
        self.detail = detail
        super().__init__(str(detail.get("message", "Backtest history request failed")))


def validate_backtest_id(value: Any) -> str:
    if not isinstance(value, str) or unquote(value) != value or not _OPAQUE_ID.fullmatch(value):
        raise HistoryError(422, {"code": "invalid_backtest_id", "message": "Invalid backtest identifier"})
    return value


class BacktestCompareService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def compare(self, backtest_ids: list[str], *, compact: bool = False) -> dict[str, Any]:
        if not isinstance(backtest_ids, list) or not 2 <= len(backtest_ids) <= 5:
            raise HistoryError(422, {"code": "invalid_compare_request", "message": "Select two to five backtests"})
        ids = [validate_backtest_id(item) for item in backtest_ids]
        if len(set(ids)) != len(ids):
            raise HistoryError(422, {"code": "duplicate_backtest_id", "message": "Backtest identifiers must be distinct"})

        store = BacktestRunStore(self.settings.paths.result_dir)
        records: list[BacktestRunRecord] = []
        for backtest_id in ids:
            try:
                records.append(store.get(backtest_id))
            except FileNotFoundError as exc:
                raise HistoryError(
                    404,
                    {"code": "backtest_not_found", "message": "Backtest run not found"},
                ) from exc
            except Exception as exc:
                raise HistoryError(
                    500,
                    {"code": "backtest_record_invalid", "message": "Backtest history record is invalid"},
                ) from exc
        runs = [_comparison_run(record) for record in records]
        if compact:
            for record, run in zip(records, runs):
                run["configuration"] = _configuration_groups(record)
                run.pop("scope")
                run.pop("provenance")
                run["extensions"] = {"raw_metrics": run["extensions"]["raw_metrics"]}
            return {"runs": runs}
        differences, warnings = _differences(records)
        return {
            "runs": runs,
            "metric_keys": ["start_value", "end_value", "total_return", "max_drawdown"],
            "differences": differences,
            "warnings": warnings,
        }


def _configuration_groups(record: BacktestRunRecord) -> dict[str, Any]:
    snapshot = record.request_snapshot or {}
    request = snapshot.get("request") or snapshot.get("effective_request") or {}
    strategy = snapshot.get("strategy") or {}
    requested = request.get("strategy")
    params = strategy.get("params")
    if params is None:
        params = requested.get("params") if isinstance(requested, dict) else request.get("params")
    policy = (snapshot.get("policy") or {}).get("value") or request.get("execution_policy")
    if not policy:
        policy = ((record.result or {}).get("payload") or {}).get("execution_policy")
    scope = record.scope
    assets = scope.get("assets") or request.get("universe") or []
    names = [f"{a.get('asset_type')}:{a.get('code')}" if isinstance(a, dict) else str(a) for a in assets]
    universe = None
    if names:
        universe = names if len(names) <= 5 else {
            "count": len(names),
            "signature": hashlib.sha256(json.dumps(names).encode()).hexdigest(),
        }
    # The strategy declares capital allocation. Only execution rules belong in the engine group.
    engine = dict(policy) if isinstance(policy, dict) else None
    books = engine.pop("books", None) if engine is not None else None
    return {
        "general": {
            **run_dates(record),
            "requested_start": (request["start_date"] or "") if "start_date" in request else None,
            "requested_end": (request["end_date"] or "") if "end_date" in request else None,
            "adjust": scope.get("adjust") or request.get("adjust"),
            "initial_cash": request.get("initial_cash"),
            "universe": universe,
        },
        "strategy": {"key": record.strategy_name, "source_hash": strategy.get("source_hash"), "params": params, "books": books},
        "engine": engine,
    }


def _comparison_run(record: BacktestRunRecord) -> dict[str, Any]:
    result = record.result
    if not isinstance(result, dict):
        raise HistoryError(
            409,
            {"code": "backtest_result_unavailable", "message": "Backtest has no readable result"},
        )
    raw_metrics = result.get("metrics")
    if not isinstance(raw_metrics, dict):
        raw_metrics = {}
    metrics = {key: _first_present(raw_metrics, aliases) for key, aliases in _METRIC_ALIASES.items()}
    recognized = {item for aliases in _METRIC_ALIASES.values() for item in aliases}
    extensions: dict[str, Any] = {
        "raw_metrics": {key: value for key, value in raw_metrics.items() if key not in recognized}
    }
    result_payload = result.get("payload")
    if not isinstance(result_payload, dict):
        result_payload = {}
    for key in _EXTENSION_KEYS:
        if key in result:
            extensions[key] = result[key]
        elif key in result_payload:
            extensions[key] = result_payload[key]

    snapshot = record.request_snapshot
    if isinstance(snapshot, dict):
        provenance = snapshot.get("data_provenance")
        if not isinstance(provenance, dict):
            inputs = snapshot.get("inputs")
            provenance = inputs.get("provenance") if isinstance(inputs, dict) else None
        if not isinstance(provenance, dict):
            provenance = {"verification": "unavailable", "reason_codes": ["unverified_data_provenance"]}
        replayability = snapshot.get("replayability")
        reason_codes = replayability.get("reason_codes", []) if isinstance(replayability, dict) else []
        if not reason_codes and replayability is None:
            reason_codes = ["unverified_replayability"]
        available = isinstance(replayability, dict) and replayability.get("status") == "available"
    else:
        provenance = {"verification": "unavailable", "reason_codes": ["missing_request_snapshot"]}
        reason_codes = ["missing_request_snapshot"]
        available = False
    return {
        "backtest_id": record.backtest_id,
        "strategy_name": record.strategy_name,
        "created_at": record.created_at,
        "scope": record.scope if isinstance(record.scope, dict) else {},
        "metrics": metrics,
        "equity_curve": result.get("equity_curve") if isinstance(result.get("equity_curve"), list) else [],
        "extensions": extensions,
        "provenance": provenance,
        "replayability": {"available": available, "reason_codes": sorted(set(reason_codes))},
    }


def _first_present(values: dict[str, Any], aliases: tuple[str, ...]) -> Any:
    for key in aliases:
        if key in values and values[key] is not None:
            return values[key]
    return None


def _differences(records: list[BacktestRunRecord]) -> tuple[list[dict[str, Any]], list[str]]:
    definitions = (
        ("start_date", lambda record, snapshot: _value(record.scope, "start_date")),
        ("end_date", lambda record, snapshot: _value(record.scope, "end_date")),
        ("initial_cash", lambda record, snapshot: _request_value(snapshot, "initial_cash")),
        ("adjust", lambda record, snapshot: _scope_or_request(snapshot, record.scope, "adjust")),
        ("price_source", lambda record, snapshot: _provenance_value(snapshot, "price_source")),
        ("costs", lambda record, snapshot: _request_value(snapshot, "cost_bps")),
        ("fee_policy", lambda record, snapshot: _fee_policy_value(snapshot)),
        ("source_revision", lambda record, snapshot: _snapshot_value(snapshot, "source_revision")),
        ("source_fingerprint", lambda record, snapshot: _snapshot_value(snapshot, "source_fingerprint")),
        ("configuration_revision", lambda record, snapshot: _configuration_value(snapshot, "revision")),
        ("value_unit", lambda record, snapshot: _result_value(record, "value_unit")),
    )
    pairs = [(record, record.request_snapshot if isinstance(record.request_snapshot, dict) else {}) for record in records]
    differences: list[dict[str, Any]] = []
    warnings: list[str] = []
    for name, getter in definitions:
        values = {record.backtest_id: getter(record, snapshot) for record, snapshot in pairs}
        normalized = {_stable_value(value) for value in values.values()}
        if len(normalized) > 1:
            differences.append({"field": name, "values": values})
        if any(value == "unknown" for value in values.values()) and name not in {"start_date", "end_date"}:
            warnings.append(f"unknown_{name}_metadata")
    if any(not isinstance(record.request_snapshot, dict) for record in records):
        warnings.append("legacy_runs_have_unknown_request_metadata")
    return differences, sorted(set(warnings))


def _value(source: Any, key: str) -> Any:
    if isinstance(source, dict) and key in source and source[key] is not None:
        return source[key]
    return "unknown"


def _request_value(snapshot: dict[str, Any], key: str) -> Any:
    for container_key in ("request", "effective_request", "effective_params"):
        container = snapshot.get(container_key)
        if not isinstance(container, dict):
            continue
        if key in container and container[key] is not None:
            return container[key]
        strategy = container.get("strategy")
        if isinstance(strategy, dict):
            params = strategy.get("params")
            if isinstance(params, dict) and key in params and params[key] is not None:
                return params[key]
        params = container.get("params")
        if isinstance(params, dict) and key in params and params[key] is not None:
            return params[key]
    return "unknown"


def _scope_or_request(snapshot: dict[str, Any], scope: dict[str, Any], key: str) -> Any:
    current_scope = snapshot.get("scope")
    if isinstance(current_scope, dict) and key in current_scope:
        return current_scope[key]
    effective_scope = snapshot.get("effective_scope")
    if isinstance(effective_scope, dict) and key in effective_scope:
        return effective_scope[key]
    if key in scope:
        return scope[key]
    return _request_value(snapshot, key)


def _provenance_value(snapshot: dict[str, Any], key: str) -> Any:
    value = _value(snapshot.get("data_provenance"), key)
    if value != "unknown":
        return value

    inputs = snapshot.get("inputs")
    if isinstance(inputs, dict):
        input_provenance = inputs.get("provenance")
        value = _value(input_provenance, key)
        if value != "unknown":
            return value

        value = _value(inputs.get("requirements"), key)
        if value != "unknown":
            return value

        if isinstance(input_provenance, dict):
            value = _value(input_provenance.get("requirements"), key)
            if value != "unknown":
                return value

    return _request_value(snapshot, key)


def _fee_policy_value(snapshot: dict[str, Any]) -> Any:
    policy = snapshot.get("policy")
    policy_value = policy.get("value") if isinstance(policy, dict) else None
    if not isinstance(policy_value, dict):
        return "unknown"
    cost = policy_value.get("cost")
    fee_schedule = policy_value.get("fee_schedule")
    if not isinstance(cost, dict) or not isinstance(fee_schedule, list):
        return "unknown"
    return {"cost": cost, "fee_schedule": fee_schedule}


def _snapshot_value(snapshot: dict[str, Any], key: str) -> Any:
    if key in snapshot and snapshot[key] is not None:
        return snapshot[key]
    if key == "source_fingerprint":
        strategy = snapshot.get("strategy")
        if isinstance(strategy, dict) and strategy.get("source_hash") is not None:
            return strategy["source_hash"]
    config = snapshot.get("configuration")
    return _value(config, key)


def _configuration_value(snapshot: dict[str, Any], key: str) -> Any:
    config = snapshot.get("configuration")
    return _value(config, key)


def _result_value(record: BacktestRunRecord, key: str) -> Any:
    return _value(record.result, key)


def _stable_value(value: Any) -> str:
    if value == "unknown":
        return "unknown"
    try:
        import json

        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    except (TypeError, ValueError):
        return repr(value)
