from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from app.market.scope import MarketScope


@dataclass(frozen=True)
class StrategyContext:
    scope: MarketScope
    market_data: dict[str, pd.DataFrame]


@dataclass(frozen=True)
class StrategyResult:
    strategy_name: str
    scope: MarketScope
    payload: dict[str, Any] = field(default_factory=dict)


class BaseStrategy(ABC):
    name: str

    @abstractmethod
    def run(self, context: StrategyContext) -> StrategyResult:
        """Run the strategy with a prepared market-data context."""
