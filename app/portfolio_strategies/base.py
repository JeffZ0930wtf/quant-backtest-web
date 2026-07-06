from __future__ import annotations

from dataclasses import dataclass, field

from app.factors.models import FactorRequest
from app.indicators.models import IndicatorRequest
from app.portfolio_backtest.models import PositionLimit
from app.screener.models import ScreenerFilter, ScreenerSort, ScreenerUniverse


@dataclass(frozen=True)
class PortfolioStrategyDefinition:
    name: str
    display_name: str
    description: str
    status: str
    universe: ScreenerUniverse
    indicators: list[IndicatorRequest]
    screening_rules: list[ScreenerFilter]
    ranking_rules: list[ScreenerSort]
    position_limits: PositionLimit
    factor_requests: list[FactorRequest] = field(default_factory=list)
    rebalance_frequency: str = "daily"
    sell_policy: str = "sell_if_not_selected"
    cash_policy: str = "fully_invest_available_cash"
    warmup_days: int = 60
    frequency: str = "daily"
    adjust: str = "none"

    def to_snapshot(self) -> dict[str, object]:
        return {
            "name": self.name,
            "display_name": self.display_name,
            "description": self.description,
            "status": self.status,
            "universe": self.universe.model_dump(mode="json"),
            "indicators": [item.model_dump(mode="json") for item in self.indicators],
            "factor_requests": [item.model_dump(mode="json") for item in self.factor_requests],
            "screening_rules": [item.model_dump(mode="json") for item in self.screening_rules],
            "ranking_rules": [item.model_dump(mode="json") for item in self.ranking_rules],
            "position_limits": self.position_limits.model_dump(mode="json"),
            "rebalance_frequency": self.rebalance_frequency,
            "sell_policy": self.sell_policy,
            "cash_policy": self.cash_policy,
            "warmup_days": self.warmup_days,
            "frequency": self.frequency,
            "adjust": self.adjust,
        }


class PortfolioStrategy:
    name: str
    display_name: str
    description: str
    status: str = "example"
    frequency: str = "daily"
    adjust: str = "none"

    def build(self) -> PortfolioStrategyDefinition:
        raise NotImplementedError

    def public_metadata(self) -> dict[str, str]:
        return {
            "name": self.name,
            "display_name": self.display_name,
            "description": self.description,
            "frequency": self.frequency,
            "adjust": self.adjust,
            "status": self.status,
        }
