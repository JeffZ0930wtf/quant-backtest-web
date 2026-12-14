from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.factors.models import FactorRequest
from app.indicators.models import IndicatorRequest
from app.market.scope import AssetRef, MarketScope
from app.screener.models import ScreenerFilter, ScreenerSort, ScreenerUniverse
from app.strategy.base import EquityPoint, PerformanceMetrics


@dataclass
class PortfolioPosition:
    asset: AssetRef
    quantity: float


@dataclass(frozen=True)
class PortfolioTrade:
    trade_date: str
    asset: AssetRef
    side: Literal["buy", "sell"]
    price: float
    quantity: float
    amount: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "trade_date": self.trade_date,
            "asset": self.asset.model_dump(mode="json"),
            "side": self.side,
            "price": self.price,
            "quantity": self.quantity,
            "amount": self.amount,
        }


@dataclass(frozen=True)
class PositionSnapshotItem:
    asset: AssetRef
    quantity: float
    close_price: float
    market_value: float
    weight: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset": self.asset.model_dump(mode="json"),
            "quantity": self.quantity,
            "close_price": self.close_price,
            "market_value": self.market_value,
            "weight": self.weight,
        }


@dataclass(frozen=True)
class PositionSnapshot:
    trade_date: str
    cash: float
    total_value: float
    positions: list[PositionSnapshotItem]

    def to_dict(self) -> dict[str, Any]:
        return {
            "trade_date": self.trade_date,
            "cash": self.cash,
            "total_value": self.total_value,
            "positions": [item.to_dict() for item in self.positions],
        }


class PositionLimit(BaseModel):
    max_positions: int = Field(default=10, ge=1)
    max_weight_per_asset: float = Field(default=0.1, gt=0, le=1)
    cash_reserve: float = Field(default=0.0, ge=0, lt=1)


class PortfolioBacktestRequest(BaseModel):
    strategy_name: str = "portfolio-screener"
    scope: MarketScope
    universe: ScreenerUniverse
    factor_requests: list[FactorRequest] = Field(default_factory=list)
    indicators: list[IndicatorRequest] = Field(default_factory=list)
    screening_rules: list[ScreenerFilter] = Field(default_factory=list)
    ranking_rules: list[ScreenerSort] = Field(default_factory=list)
    position_limits: PositionLimit = Field(default_factory=PositionLimit)

    @model_validator(mode="after")
    def validate_scope(self) -> "PortfolioBacktestRequest":
        if not self.scope.start_date or not self.scope.end_date:
            msg = "Portfolio backtest requires start_date and end_date."
            raise ValueError(msg)
        return self


@dataclass(frozen=True)
class DailySelection:
    trade_date: str
    selection_date: str
    execution_date: str
    candidates: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "trade_date": self.trade_date,
            "selection_date": self.selection_date,
            "execution_date": self.execution_date,
            "candidates": self.candidates,
        }


@dataclass(frozen=True)
class PortfolioBacktestResult:
    strategy_name: str
    scope: MarketScope
    equity_curve: list[EquityPoint]
    trades: list[PortfolioTrade]
    positions: list[PositionSnapshot]
    daily_selections: list[DailySelection]
    metrics: PerformanceMetrics
    payload: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    asset_contributions: list[dict[str, Any]] = field(default_factory=list)
    best_asset: dict[str, Any] | None = None
    worst_asset: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy_name": self.strategy_name,
            "scope": self.scope.model_dump(mode="json"),
            "equity_curve": [
                {
                    "trade_date": item.trade_date,
                    "value": item.value,
                    "return_rate": item.return_rate,
                }
                for item in self.equity_curve
            ],
            "trades": [item.to_dict() for item in self.trades],
            "positions": [item.to_dict() for item in self.positions],
            "daily_selections": [item.to_dict() for item in self.daily_selections],
            "metrics": {
                "start_value": self.metrics.start_value,
                "end_value": self.metrics.end_value,
                "total_return": self.metrics.total_return,
                "max_drawdown": self.metrics.max_drawdown,
            },
            "payload": self.payload,
            "warnings": self.warnings,
            "asset_contributions": self.asset_contributions,
            "best_asset": self.best_asset,
            "worst_asset": self.worst_asset,
        }
