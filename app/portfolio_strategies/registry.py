from __future__ import annotations

from app.portfolio_strategies.base import PortfolioStrategy
from app.portfolio_strategies.examples import MaVolumeBreakoutStrategy


_STRATEGIES: dict[str, PortfolioStrategy] = {
    MaVolumeBreakoutStrategy.name: MaVolumeBreakoutStrategy(),
}


def list_portfolio_strategies() -> list[PortfolioStrategy]:
    return list(_STRATEGIES.values())


def get_portfolio_strategy(name: str) -> PortfolioStrategy:
    try:
        return _STRATEGIES[name]
    except KeyError:
        msg = f"Unknown portfolio strategy: {name}"
        raise ValueError(msg) from None

