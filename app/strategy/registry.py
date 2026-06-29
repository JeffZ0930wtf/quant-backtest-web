from __future__ import annotations

from app.strategy.base import BaseStrategy
from app.strategy.examples import BuyAndHoldStrategy, Ma5CrossStrategy


def get_strategy(name: str) -> BaseStrategy:
    strategies: dict[str, BaseStrategy] = {
        "buy-and-hold": BuyAndHoldStrategy(),
        "ma5-cross": Ma5CrossStrategy(),
    }
    try:
        return strategies[name]
    except KeyError as exc:
        msg = f"Unknown strategy: {name}"
        raise ValueError(msg) from exc
