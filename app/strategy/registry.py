from __future__ import annotations

from app.strategy.base import BaseStrategy
from app.strategy.examples import BuyAndHoldStrategy


def get_strategy(name: str) -> BaseStrategy:
    strategies: dict[str, BaseStrategy] = {
        "buy-and-hold": BuyAndHoldStrategy(),
    }
    try:
        return strategies[name]
    except KeyError as exc:
        msg = f"Unknown strategy: {name}"
        raise ValueError(msg) from exc
