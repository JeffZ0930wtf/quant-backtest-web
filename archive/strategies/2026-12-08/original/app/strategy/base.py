from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Literal

import pandas as pd

from app.market.scope import AssetRef, MarketScope


@dataclass(frozen=True)
class StrategyContext:
    scope: MarketScope
    market_data: dict[str, pd.DataFrame]
    input_observer: Callable[[dict[str, Any]], None] | None = None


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
                    "drawdown": item.drawdown,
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
                    "fee": item.fee,
                    "reason": item.reason,
                    "cash_after": item.cash_after,
                    "position_after": item.position_after,
                    "pnl": item.pnl,
                }
                for item in self.trades
            ],
            "metrics": self.metrics.to_dict(),
        }


@dataclass(frozen=True)
class EquityPoint:
    trade_date: str
    value: float
    return_rate: float
    drawdown: float = 0.0


@dataclass(frozen=True)
class TradeRecord:
    trade_date: str
    asset: AssetRef
    side: Literal["buy", "sell"]
    price: float
    quantity: float
    amount: float
    fee: float = 0.0
    reason: str = "signal"
    cash_after: float = 0.0
    position_after: float = 0.0
    pnl: float | None = None
    """Round-trip net PnL (fees included) — only filled on the closing side."""


@dataclass(frozen=True)
class PerformanceMetrics:
    initial_value: float = 0.0
    final_value: float = 0.0
    total_return: float = 0.0
    cagr: float = 0.0
    max_drawdown: float = 0.0
    volatility: float = 0.0
    sharpe: float = 0.0
    sortino: float = 0.0
    calmar: float = 0.0
    exposure: float = 0.0
    turnover: float = 0.0
    trade_count: int = 0
    win_rate: float = 0.0
    avg_trade_return: float = 0.0
    profit_factor: float = 0.0

    # 兼容旧字段名（等价于 initial_value / final_value）
    @property
    def start_value(self) -> float:
        return self.initial_value

    @property
    def end_value(self) -> float:
        return self.final_value

    def to_dict(self) -> dict[str, float | int]:
        return {
            "initial_value": self.initial_value,
            "final_value": self.final_value,
            "start_value": self.initial_value,
            "end_value": self.final_value,
            "total_return": self.total_return,
            "cagr": self.cagr,
            "max_drawdown": self.max_drawdown,
            "volatility": self.volatility,
            "sharpe": self.sharpe,
            "sortino": self.sortino,
            "calmar": self.calmar,
            "exposure": self.exposure,
            "turnover": self.turnover,
            "trade_count": self.trade_count,
            "win_rate": self.win_rate,
            "avg_trade_return": self.avg_trade_return,
            "profit_factor": self.profit_factor,
        }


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
