from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal

import pandas as pd

from app.market.scope import AssetRef, MarketScope


@dataclass(frozen=True)
class StrategyContext:
    scope: MarketScope
    market_data: dict[str, pd.DataFrame]


class StrategyType(str, Enum):
    CUSTOM = "custom"
    SIGNAL = "signal"


@dataclass(frozen=True)
class StrategySpec:
    name: str
    strategy: Any
    strategy_type: StrategyType


@dataclass(frozen=True)
class StrategyResult:
    strategy_name: str
    scope: MarketScope
    payload: dict[str, Any] = field(default_factory=dict)
    equity_curve: list["EquityPoint"] = field(default_factory=list)
    trades: list["TradeRecord"] = field(default_factory=list)
    metrics: "PerformanceMetrics" = field(default_factory=lambda: PerformanceMetrics())

    def to_dict(self) -> dict[str, object]:
        return {
            "strategy_name": self.strategy_name,
            "scope": self.scope.model_dump(mode="json"),
            "payload": self.payload,
            "equity_curve": [
                {
                    "trade_date": item.trade_date,
                    "value": item.value,
                    "return_rate": item.return_rate,
                }
                for item in self.equity_curve
            ],
            "trades": [
                {
                    "trade_date": item.trade_date,
                    "asset": item.asset.model_dump(mode="json"),
                    "side": item.side,
                    "price": item.price,
                    "quantity": item.quantity,
                    "amount": item.amount,
                }
                for item in self.trades
            ],
            "metrics": {
                "start_value": self.metrics.start_value,
                "end_value": self.metrics.end_value,
                "total_return": self.metrics.total_return,
                "max_drawdown": self.metrics.max_drawdown,
            },
        }


@dataclass(frozen=True)
class EquityPoint:
    trade_date: str
    value: float
    return_rate: float


@dataclass(frozen=True)
class TradeRecord:
    trade_date: str
    asset: AssetRef
    side: Literal["buy", "sell"]
    price: float
    quantity: float
    amount: float


@dataclass(frozen=True)
class PerformanceMetrics:
    start_value: float = 0.0
    end_value: float = 0.0
    total_return: float = 0.0
    max_drawdown: float = 0.0


class BaseStrategy(ABC):
    name: str

    @abstractmethod
    def run(self, context: StrategyContext) -> StrategyResult:
        """Run the strategy with a prepared market-data context."""


class SignalStrategy(ABC):
    name: str
    required_history_bars: int = 0

    @abstractmethod
    def generate_signal(self, context: Any) -> Any:
        """Generate a trading signal from pre-execution history."""

    def result_payload(self) -> dict[str, Any]:
        return {}
