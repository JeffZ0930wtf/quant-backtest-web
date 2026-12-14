"""Persisted engine settings, separate from strategy decision sources."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from app.backtest.costs import TradeCost
from app.backtest.orders import (
    BookSpec,
    ExecutionPolicy,
)
from app.core.config import PROJECT_ROOT, Settings


@dataclass(frozen=True)
class EngineEnvironment:
    """Complete engine behavior for a run, excluding strategy books."""

    cost: TradeCost
    fee_schedule: tuple[tuple[str, float, float], ...] = ()
    model_id: str = "daily_ohlc_exact"
    model_version: int = 1
    insufficient_cash: str = "resize"
    settlement: str = "T1"
    missing_bar: str = "wait"
    zero_volume: str = "block"
    missing_volume: str = "allow"
    terminal: str = "mark"

    def __post_init__(self) -> None:
        if not isinstance(self.cost, TradeCost):
            raise TypeError("engine environment cost must be a TradeCost")
        try:
            policy = ExecutionPolicy(
                cost=self.cost,
                fee_schedule=tuple(tuple(entry) for entry in self.fee_schedule),
                books=(BookSpec("main", 1.0),),
                model_id=self.model_id,
                model_version=self.model_version,
                insufficient_cash=self.insufficient_cash,  # type: ignore[arg-type]
                settlement=self.settlement,  # type: ignore[arg-type]
                missing_bar=self.missing_bar,  # type: ignore[arg-type]
                zero_volume=self.zero_volume,  # type: ignore[arg-type]
                missing_volume=self.missing_volume,  # type: ignore[arg-type]
                terminal=self.terminal,  # type: ignore[arg-type]
            )
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid engine environment: {exc}") from exc
        object.__setattr__(self, "fee_schedule", policy.fee_schedule)


_ENVIRONMENT_FIELDS = {
    "cost",
    "fee_schedule",
    "model_id",
    "model_version",
    "insufficient_cash",
    "settlement",
    "missing_bar",
    "zero_volume",
    "missing_volume",
    "terminal",
}
_COST_FIELDS = {
    "commission_bps",
    "fixed_fee",
    "min_commission",
    "stamp_duty_bps",
    "slippage_bps",
    "lot_size",
    "allow_fractional",
}


def factory_default_environment() -> EngineEnvironment:
    return EngineEnvironment(
        cost=TradeCost(
            commission_bps=0.8,
            min_commission=0,
            stamp_duty_bps=0,
            slippage_bps=0,
            lot_size=100,
            allow_fractional=False,
            fixed_fee=5,
        ),
        settlement="T1",
    )


def environment_config_path(settings: Settings | None = None) -> Path:
    root = Path(settings.project_root) if settings is not None else PROJECT_ROOT
    return root / "config" / "engine_environment.json"


def load_default_environment(settings: Settings) -> EngineEnvironment:
    return load_default_environment_with_source(settings)[0]


def load_default_environment_with_source(settings: Settings) -> tuple[EngineEnvironment, str]:
    path = environment_config_path(settings)
    if not path.exists():
        return factory_default_environment(), "factory"
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot read engine environment configuration: {exc}") from exc
    try:
        environment = deserialize_environment(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid engine environment configuration: {exc}") from exc
    return environment, "stored"


def save_default_environment(settings: Settings, environment: EngineEnvironment) -> EngineEnvironment:
    if not isinstance(environment, EngineEnvironment):
        raise TypeError("environment must be an EngineEnvironment")
    path = environment_config_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(serialize_environment(environment), ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    descriptor, temporary = tempfile.mkstemp(prefix=".engine_environment.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
    return environment


def serialize_environment(environment: EngineEnvironment) -> dict[str, Any]:
    if not isinstance(environment, EngineEnvironment):
        raise TypeError("environment must be an EngineEnvironment")
    return {
        "cost": {
            "commission_bps": environment.cost.commission_bps,
            "fixed_fee": environment.cost.fixed_fee,
            "min_commission": environment.cost.min_commission,
            "stamp_duty_bps": environment.cost.stamp_duty_bps,
            "slippage_bps": environment.cost.slippage_bps,
            "lot_size": environment.cost.lot_size,
            "allow_fractional": environment.cost.allow_fractional,
        },
        "fee_schedule": [
            {"effective_date": date, "buy_bps": buy_bps, "sell_bps": sell_bps}
            for date, buy_bps, sell_bps in environment.fee_schedule
        ],
        "model_id": environment.model_id,
        "model_version": environment.model_version,
        "insufficient_cash": environment.insufficient_cash,
        "settlement": environment.settlement,
        "missing_bar": environment.missing_bar,
        "zero_volume": environment.zero_volume,
        "missing_volume": environment.missing_volume,
        "terminal": environment.terminal,
    }


def deserialize_environment(value: Mapping[str, Any]) -> EngineEnvironment:
    if not isinstance(value, Mapping):
        raise TypeError("engine environment must be an object")
    unknown = set(value) - _ENVIRONMENT_FIELDS
    missing = _ENVIRONMENT_FIELDS - set(value)
    if unknown:
        raise ValueError(f"unknown engine environment field: {', '.join(sorted(map(str, unknown)))}")
    if missing:
        raise ValueError(f"missing engine environment field: {', '.join(sorted(missing))}")
    cost_data = value["cost"]
    if not isinstance(cost_data, Mapping):
        raise TypeError("engine environment cost must be an object")
    if set(cost_data) != _COST_FIELDS:
        raise ValueError("engine environment cost fields do not match the schema")
    cost = TradeCost(**dict(cost_data))

    schedule_data = value["fee_schedule"]
    if not isinstance(schedule_data, (list, tuple)):
        raise TypeError("engine environment fee_schedule must be a list")
    fee_schedule: list[tuple[Any, Any, Any]] = []
    for entry in schedule_data:
        if not isinstance(entry, Mapping) or set(entry) != {"effective_date", "buy_bps", "sell_bps"}:
            raise ValueError("engine environment fee schedule entry fields do not match the schema")
        fee_schedule.append((entry["effective_date"], entry["buy_bps"], entry["sell_bps"]))
    return EngineEnvironment(
        cost=cost,
        fee_schedule=tuple(fee_schedule),
        model_id=value["model_id"],
        model_version=value["model_version"],
        insufficient_cash=value["insufficient_cash"],
        settlement=value["settlement"],
        missing_bar=value["missing_bar"],
        zero_volume=value["zero_volume"],
        missing_volume=value["missing_volume"],
        terminal=value["terminal"],
    )


def environment_from_policy(policy: ExecutionPolicy) -> EngineEnvironment:
    if not isinstance(policy, ExecutionPolicy):
        raise TypeError("policy must be an ExecutionPolicy")
    return EngineEnvironment(
        cost=policy.cost,
        fee_schedule=policy.fee_schedule,
        model_id=policy.model_id,
        model_version=policy.model_version,
        insufficient_cash=policy.insufficient_cash,
        settlement=policy.settlement,
        missing_bar=policy.missing_bar,
        zero_volume=policy.zero_volume,
        missing_volume=policy.missing_volume,
        terminal=policy.terminal,
    )


def compose_execution_policy(environment: EngineEnvironment, books: tuple[BookSpec, ...]) -> ExecutionPolicy:
    if not isinstance(environment, EngineEnvironment):
        raise TypeError("environment must be an EngineEnvironment")
    return ExecutionPolicy(
        cost=environment.cost,
        fee_schedule=environment.fee_schedule,
        books=books,
        model_id=environment.model_id,
        model_version=environment.model_version,
        insufficient_cash=environment.insufficient_cash,  # type: ignore[arg-type]
        settlement=environment.settlement,  # type: ignore[arg-type]
        missing_bar=environment.missing_bar,  # type: ignore[arg-type]
        zero_volume=environment.zero_volume,  # type: ignore[arg-type]
        missing_volume=environment.missing_volume,  # type: ignore[arg-type]
        terminal=environment.terminal,  # type: ignore[arg-type]
    )


__all__ = [
    "EngineEnvironment",
    "factory_default_environment",
    "environment_config_path",
    "load_default_environment",
    "load_default_environment_with_source",
    "save_default_environment",
    "serialize_environment",
    "deserialize_environment",
    "environment_from_policy",
    "compose_execution_policy",
]
