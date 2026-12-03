from __future__ import annotations

from dataclasses import replace
from typing import Any, Mapping

from app.strategy.amv import AmvStrategy, configure_strategy
from app.strategy.amv_scale import (
    AmvScaleStrategy,
    SCALE_PARAMETER_DEFAULTS,
    configure_scale_strategy,
)
from app.strategy.b1_gate import (
    B1GateStrategy,
    PARAMETER_DEFAULTS as B1_GATE_DEFAULTS,
    configure_strategy as configure_b1_gate,
)
from app.strategy.base import StrategySpec, StrategyType
from app.strategy.examples import BuyAndHoldStrategy, Ma5CrossStrategy

#: Default parameters per strategy, exposed to the HTTP list endpoint so the
#: frontend can render an input for every knob. Keep JSON serializable.
STRATEGY_PARAMETER_DEFAULTS: dict[str, dict[str, Any]] = {
    "buy-and-hold": {"initial_cash": 1_000_000.0},
    "ma5-cross": {"ma_window": 5},
    "amv-0amv": AmvStrategy.parameter_defaults(),
    "amv-scale": dict(SCALE_PARAMETER_DEFAULTS),
    "b1-gate": dict(B1_GATE_DEFAULTS),
}


def _build_strategies() -> dict[str, StrategySpec]:
    return {
        "buy-and-hold": StrategySpec(
            name="buy-and-hold",
            strategy=BuyAndHoldStrategy(),
            strategy_type=StrategyType.CUSTOM,
        ),
        "ma5-cross": StrategySpec(
            name="ma5-cross",
            strategy=Ma5CrossStrategy(),
            strategy_type=StrategyType.SIGNAL,
        ),
        "amv-0amv": StrategySpec(
            name="amv-0amv",
            strategy=AmvStrategy(),
            strategy_type=StrategyType.CUSTOM,
        ),
        "amv-scale": StrategySpec(
            name="amv-scale",
            strategy=AmvScaleStrategy(),
            strategy_type=StrategyType.CUSTOM,
        ),
        "b1-gate": StrategySpec(
            name="b1-gate",
            strategy=B1GateStrategy(),
            strategy_type=StrategyType.CUSTOM,
        ),
    }


def get_strategy(name: str, params: Mapping[str, Any] | None = None) -> StrategySpec:
    """Return the registered strategy; optional ``params`` override its defaults."""
    strategies = _build_strategies()
    try:
        spec = strategies[name]
    except KeyError as exc:
        msg = f"Unknown strategy: {name}"
        raise ValueError(msg) from exc
    if params:
        strategy = spec.strategy
        if isinstance(strategy, AmvScaleStrategy):
            strategy = configure_scale_strategy(strategy, params)
        elif isinstance(strategy, B1GateStrategy):
            strategy = configure_b1_gate(strategy, params)
        else:
            strategy = configure_strategy(strategy, params)
        spec = replace(spec, strategy=strategy)
    return spec


def get_strategy_parameters(name: str) -> dict[str, Any]:
    """Default parameters of one strategy (for GET /strategy or the run form)."""
    if name not in _build_strategies():
        msg = f"Unknown strategy: {name}"
        raise ValueError(msg)
    return dict(STRATEGY_PARAMETER_DEFAULTS.get(name, {}))


def list_strategies() -> list[dict[str, Any]]:
    """Catalog of registered strategies + their default parameters."""
    return [
        {
            "name": name,
            "strategy_type": spec.strategy_type.value,
            "parameters": dict(STRATEGY_PARAMETER_DEFAULTS.get(name, {})),
        }
        for name, spec in _build_strategies().items()
    ]
