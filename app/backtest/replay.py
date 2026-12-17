from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from app.backtest.commands import ExecutionError, RunCommand
from app.backtest.execution import BacktestExecutionService
from app.backtest.results import HistoryError, validate_backtest_id
from app.backtest.orders import deserialize_execution_policy
from app.backtest.run_settings import migrate_legacy_execution_params
from app.backtest.runs import BacktestRunStatus, BacktestRunStore
from app.core.config import Settings
from app.strategy_runtime.loader import (
    StrategyNotFoundError,
    StrategyRetiredError,
    StrategySourceError,
    canonical_key,
    freeze_source,
    load_source,
    read_source,
    validate_source,
)
from app.tasks.service import TaskService


_ENGINE_ID = "app.backtest.engine.BacktestEngine"


class ReplayService:
    """Read historical results and derive reruns only from current-engine snapshots."""

    def __init__(
        self,
        settings: Settings,
        tasks: TaskService,
        *,
        execution_service: BacktestExecutionService | None = None,
    ) -> None:
        self.settings = settings
        self.tasks = tasks
        self.execution_service = execution_service or BacktestExecutionService(settings, tasks)

    def inspect(self, backtest_id: str) -> dict[str, Any]:
        record = self._get_record(backtest_id)
        plan = self._current_plan(record.request_snapshot)
        if plan is None:
            policy_issue = self._unsupported_policy_issue(record.request_snapshot)
            if policy_issue is not None:
                return {
                    "source_backtest_id": record.backtest_id,
                    "replayable": False,
                    "exact_available": False,
                    **policy_issue,
                    "required_permissions": [],
                }
            return {
                "source_backtest_id": record.backtest_id,
                "replayable": False,
                "exact_available": False,
                "reason_codes": ["legacy_engine_history_read_only"],
                "drift": [],
                "required_permissions": [],
            }
        if isinstance(plan, dict):
            return {
                "source_backtest_id": record.backtest_id,
                "replayable": False,
                "exact_available": False,
                **plan,
                "required_permissions": [],
            }
        return self._inspection(record.backtest_id, plan)
    def prepare_command(
        self,
        backtest_id: str,
        *,
        allow_data_change: bool = False,
        allow_source_change: bool = False,
    ) -> RunCommand:
        if type(allow_data_change) is not bool or type(allow_source_change) is not bool:
            raise HistoryError(422, {"code": "invalid_replay_request", "message": "Replay permissions must be booleans"})
        record = self._get_record(backtest_id)
        plan = self._current_plan(record.request_snapshot)
        if plan is None:
            policy_issue = self._unsupported_policy_issue(record.request_snapshot)
            if policy_issue is not None:
                raise HistoryError(
                    410,
                    {
                        "code": policy_issue["reason_codes"][0],
                        "message": (
                            "Saved execution policy model or version is unsupported by the current engine"
                            if policy_issue["reason_codes"][0] == "execution_policy_model_unsupported"
                            else "Saved schema-2 execution policy is invalid"
                            if policy_issue["reason_codes"][0] == "execution_policy_invalid"
                            else "Saved execution policy schema is unsupported"
                        ),
                        **policy_issue,
                        "required_permissions": [],
                    },
                )
            raise HistoryError(
                410,
                {
                    "code": "legacy_engine_history_read_only",
                    "message": "Legacy-engine history is read only and cannot be replayed",
                    "reason_codes": ["legacy_engine_history_read_only"],
                },
            )
        if isinstance(plan, dict):
            code = plan["reason_codes"][0]
            status = 409 if code == "strategy_books_changed" else 410
            raise HistoryError(
                status,
                {
                    "code": code,
                    "message": plan.get("message", "Saved strategy or policy cannot be replayed"),
                    **plan,
                    "required_permissions": [],
                },
            )
        snapshot, key, source, source_changed, _notices = plan
        inspection = self._inspection(record.backtest_id, plan)
        required = ["allow_data_change"]
        if source_changed:
            required.append("allow_source_change")
        missing = [item for item in required if not (
            (item == "allow_data_change" and allow_data_change)
            or (item == "allow_source_change" and allow_source_change)
        )]
        if missing:
            raise HistoryError(
                409,
                {
                    "code": "replay_drift",
                    "message": "Current-engine rerun requires explicit permission for changed or unverified inputs",
                    "reason_codes": inspection["reason_codes"],
                    "drift": inspection["drift"],
                    "required_permissions": missing,
                },
            )

        payload = self._payload(snapshot, key, source)
        lineage = {
            "source_backtest_id": record.backtest_id,
            "mode": "derived",
            "accepted_changes": {
                "data": True,
                "source": bool(source_changed and allow_source_change),
            },
            "drift": inspection["drift"],
        }
        identities = snapshot["inputs"].get("identities", [])
        versions = {item["asset"]: item["sha256"] for item in identities
                    if isinstance(item, dict) and item.get("kind") in {"valuation", "members", "sw", "tracking", "all"}
                    and str(item.get("asset", "")).startswith(item["kind"] + ":")}
        if versions:
            lineage["reference_versions"] = versions
        return RunCommand(
            entry="unified",
            payload=payload,
            persist=True,
            replay_context=lineage,
        )

    def submit(
        self,
        backtest_id: str,
        *,
        allow_data_change: bool = False,
        allow_source_change: bool = False,
        submission_id: Any | None = None,
    ) -> Any:
        raw_request = {
            "backtest_id": backtest_id,
            "allow_data_change": allow_data_change,
            "allow_source_change": allow_source_change,
        }
        fingerprint = hashlib.sha256(
            json.dumps(raw_request, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        ).hexdigest()
        return self.execution_service.submit(
            lambda: self.prepare_command(
                backtest_id,
                allow_data_change=allow_data_change,
                allow_source_change=allow_source_change,
            ),
            submission_id=submission_id,
            request_fingerprint=fingerprint,
            submission_summary={
                "replay_request": {
                    "backtest_id": backtest_id,
                    "allow_data_change": allow_data_change,
                    "allow_strategy_change": allow_source_change,
                }
            },
        )

    def run(
        self,
        backtest_id: str,
        *,
        allow_data_change: bool = False,
        allow_source_change: bool = False,
    ) -> dict[str, Any]:
        command = self.prepare_command(
            backtest_id,
            allow_data_change=allow_data_change,
            allow_source_change=allow_source_change,
        )
        lineage = command.replay_context
        try:
            outcome = self.execution_service.run(command)
        except ExecutionError as exc:
            detail = exc.response_body.get("detail")
            message = detail if isinstance(detail, str) else "Current-engine rerun failed"
            raise HistoryError(
                exc.status_code,
                {
                    "code": "replay_execution_failed",
                    "message": message,
                    **({"backtest_id": exc.backtest_id} if exc.backtest_id else {}),
                    **({"task_id": exc.task_id} if exc.task_id else {}),
                },
            ) from exc
        if not outcome.backtest_id:
            raise HistoryError(500, {"code": "replay_execution_failed", "message": "Rerun did not create a result"})
        rerun = BacktestRunStore(self.settings.paths.result_dir, create_dirs=False).get(outcome.backtest_id)
        return {
            "backtest_id": outcome.backtest_id,
            "task_id": outcome.task_id,
            "result": outcome.payload,
            "replay": (
                rerun.request_snapshot.get("lineage")
                if isinstance(rerun.request_snapshot, dict)
                else lineage
            ),
        }

    def _get_record(self, backtest_id: str):
        source_id = validate_backtest_id(backtest_id)
        try:
            record = BacktestRunStore(self.settings.paths.result_dir, create_dirs=False).get(source_id)
        except FileNotFoundError as exc:
            raise HistoryError(404, {"code": "backtest_not_found", "message": "Backtest run not found"}) from exc
        except Exception as exc:
            raise HistoryError(500, {"code": "backtest_record_invalid", "message": "Backtest history record is invalid"}) from exc
        if record.status is not BacktestRunStatus.SUCCESS or not isinstance(record.result, dict):
            raise HistoryError(409, {"code": "replay_unavailable", "message": "Backtest has no successful result"})
        return record

    @staticmethod
    def _unsupported_policy_issue(snapshot: Any) -> dict[str, Any] | None:
        if not isinstance(snapshot, dict):
            return None
        engine = snapshot.get("engine")
        if not isinstance(engine, dict) or engine.get("identity") != _ENGINE_ID:
            return None
        policy_container = snapshot.get("policy")
        policy = policy_container.get("value") if isinstance(policy_container, dict) else None
        version = policy.get("schema_version") if isinstance(policy, dict) else None
        if isinstance(policy, dict) and version == 2:
            try:
                deserialize_execution_policy(policy)
            except (TypeError, ValueError) as exc:
                error_text = str(exc)
                if "unsupported execution model version" in error_text:
                    code = "execution_policy_model_unsupported"
                    actual = "unsupported_model_version"
                    reason = "model_version_unsupported"
                elif "unknown execution model" in error_text:
                    code = "execution_policy_model_unsupported"
                    actual = "unknown_model_id"
                    reason = "model_id_unsupported"
                else:
                    code = "execution_policy_invalid"
                    actual = "invalid_schema_2_policy"
                    reason = "policy_schema_2_invalid"
            else:
                return None
        else:
            code = "execution_policy_schema_unsupported"
            actual = "schema_version_2_required"
            reason = "schema_version_missing" if version is None else "schema_version_unsupported"
        expected = policy_container.get("hash") if isinstance(policy_container, dict) else None
        return {
            "reason_codes": [code],
            "drift": [{
                "component": "policy",
                "identity": "execution_policy",
                "expected": expected if isinstance(expected, str) else "missing",
                "actual": actual,
                "reason": reason,
            }],
        }
    @staticmethod
    def _current_plan(snapshot: Any) -> tuple[dict[str, Any], str, str, bool, list[dict[str, Any]]] | dict[str, Any] | None:
        if not isinstance(snapshot, dict):
            return None
        engine = snapshot.get("engine")
        strategy = snapshot.get("strategy")
        inputs = snapshot.get("inputs")
        policy = snapshot.get("policy")
        policy_issue = ReplayService._unsupported_policy_issue(snapshot)
        scope = snapshot.get("scope")
        capital = snapshot.get("capital")
        if (
            not isinstance(engine, dict)
            or engine.get("identity") != _ENGINE_ID
            or not isinstance(strategy, dict)
            or not isinstance(inputs, dict)
            or not isinstance(inputs.get("hash"), str)
            or not isinstance(policy, dict)
            or policy_issue is not None
            or not isinstance(scope, dict)
            or not isinstance(capital, dict)
        ):
            return None
        policy_container = snapshot.get("policy")
        policy_value = policy_container.get("value") if isinstance(policy_container, dict) else None
        try:
            saved_policy = deserialize_execution_policy(policy_value)
        except (TypeError, ValueError):
            return None
        raw_key = strategy.get("key")
        try:
            key = canonical_key(raw_key)
        except StrategyRetiredError:
            return {
                "reason_codes": ["strategy_source_retired"],
                "message": f"Strategy source is retired: {raw_key}",
                "drift": [{
                    "component": "source",
                    "identity": "strategy_key",
                    "expected": raw_key if isinstance(raw_key, str) else "missing",
                    "actual": "retired",
                    "reason": "source_retired",
                }],
            }
        except (StrategyNotFoundError, ValueError):
            return None
        source = read_source(key)
        params = strategy.get("params")
        if not isinstance(params, dict):
            return None
        try:
            source = freeze_source(source)
            validation = validate_source(source, key=key)
        except StrategySourceError as exc:
            error_text = str(exc)
            if "execution_policy() is retired" in error_text:
                code = "legacy_execution_policy_unsupported"
                reason = "legacy_execution_policy_unsupported"
            else:
                code = "strategy_source_invalid"
                reason = "current_source_invalid"
            return {
                "reason_codes": [code],
                "message": error_text,
                "drift": [{
                    "component": "source",
                    "identity": "strategy_source",
                    "expected": strategy.get("source_hash", "missing"),
                    "actual": "unsupported",
                    "reason": reason,
                }],
            }
        try:
            clean_params, notices = migrate_legacy_execution_params(
                params,
                validation["default_params"],
                key,
                complete_policy=True,
            )
            current_strategy = load_source(source, clean_params, key=key)
        except ValueError as exc:
            return {
                "reason_codes": ["strategy_params_unsupported"],
                "message": str(exc),
                "drift": [{
                    "component": "strategy",
                    "identity": "params",
                    "expected": "saved_parameters",
                    "actual": "unsupported_by_current_source",
                    "reason": "unknown_business_parameter",
                }],
            }
        if current_strategy.books() != saved_policy.books:
            return {
                "reason_codes": ["strategy_books_changed"],
                "message": "Current strategy books() do not match the saved execution policy books",
                "drift": [{
                    "component": "strategy",
                    "identity": "books",
                    "expected": [
                        {"book_id": book.book_id, "weight": book.weight}
                        for book in saved_policy.books
                    ],
                    "actual": [
                        {"book_id": book.book_id, "weight": book.weight}
                        for book in current_strategy.books()
                    ],
                    "reason": "strategy_books_changed",
                }],
            }
        expected = strategy.get("source_hash")
        if not isinstance(expected, str) or len(expected) != 64:
            return None
        actual = hashlib.sha256(source.encode("utf-8")).hexdigest()
        return snapshot, key, source, expected != actual, notices

    @staticmethod
    def _inspection(
        backtest_id: str,
        plan: tuple[dict[str, Any], str, str, bool, list[dict[str, Any]]],
    ) -> dict[str, Any]:
        snapshot, key, source, source_changed, notices = plan
        drift = [
            {
                "component": "data",
                "identity": "input_fingerprint",
                "expected": snapshot["inputs"]["hash"],
                "actual": "unknown",
                "reason": "current_hash_unavailable",
            }
        ]
        if source_changed:
            drift.append({
                "component": "source",
                "identity": "source_hash",
                "expected": snapshot["strategy"]["source_hash"],
                "actual": hashlib.sha256(source.encode("utf-8")).hexdigest(),
                "reason": "fingerprint_changed",
            })
        required = ["allow_data_change"]
        if source_changed:
            required.append("allow_source_change")
        return {
            "source_backtest_id": backtest_id,
            "replayable": True,
            "exact_available": False,
            "reason_codes": ["data_fingerprint_unverified"] + (
                ["source_fingerprint_changed"] if source_changed else []
            ) + (["legacy_execution_params_migratable"] if notices else []),
            "drift": drift,
            "required_permissions": required,
            "strategy_key": key,
            "notices": notices,
        }

    @staticmethod
    def _payload(snapshot: dict[str, Any], key: str, source: str) -> dict[str, Any]:
        scope = snapshot["scope"]
        assets = scope.get("assets")
        if not isinstance(assets, list):
            raise HistoryError(409, {"code": "replay_unavailable", "message": "Saved strategy scope cannot be mapped"})
        universe = []
        for item in assets:
            if not isinstance(item, dict) or not item.get("asset_type") or not item.get("code"):
                raise HistoryError(409, {"code": "replay_unavailable", "message": "Saved strategy scope cannot be mapped"})
            universe.append(f"{item['asset_type']}:{item['code']}")
        if not universe:
            raise HistoryError(409, {"code": "replay_unavailable", "message": "Saved strategy scope cannot be mapped"})
        policy = snapshot["policy"].get("value")
        if not isinstance(policy, dict) or policy.get("schema_version") != 2:
            raise HistoryError(409, {"code": "execution_policy_schema_unsupported", "message": "Saved execution policy cannot be mapped for replay"})
        try:
            deserialize_execution_policy(policy)
        except (TypeError, ValueError) as exc:
            raise HistoryError(409, {"code": "execution_policy_invalid", "message": "Saved execution policy is invalid"}) from exc
        params = snapshot["strategy"].get("params")
        capital = snapshot["capital"].get("initial_cash")
        return {
            "strategy": {"name": key, "source": source, "params": params, "universe": universe},
            "universe": universe,
            "start_date": scope.get("start_date"),
            "end_date": scope.get("end_date"),
            "initial_cash": capital,
            "adjust": scope.get("adjust", "qfq"),
            "execution_policy": policy,
        }


__all__ = ["ReplayService"]

