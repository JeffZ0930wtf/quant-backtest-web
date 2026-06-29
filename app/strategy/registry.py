from __future__ import annotations

from app.strategy.base import StrategySpec, StrategyType
from app.strategy.examples import BuyAndHoldStrategy, Ma5CrossStrategy


def get_strategy(name: str) -> StrategySpec:
    strategies: dict[str, StrategySpec] = {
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
    }
    try:
        return strategies[name]
    except KeyError as exc:
        msg = f"Unknown strategy: {name}"
        raise ValueError(msg) from exc
