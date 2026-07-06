from __future__ import annotations

from app.factors.models import FactorRequest
from app.indicators.models import IndicatorRequest
from app.portfolio_backtest.models import PositionLimit
from app.portfolio_strategies.base import PortfolioStrategy, PortfolioStrategyDefinition
from app.screener.models import ScreenerFilter, ScreenerSort, ScreenerUniverse


class MaVolumeBreakoutStrategy(PortfolioStrategy):
    name = "ma-volume-breakout"
    display_name = "均线放量突破"
    description = "示例组合策略：均线过滤、成交额排序、固定仓位约束。"
    status = "example"
    frequency = "daily"
    adjust = "none"

    def build(self) -> PortfolioStrategyDefinition:
        return PortfolioStrategyDefinition(
            name=self.name,
            display_name=self.display_name,
            description=self.description,
            status=self.status,
            universe=ScreenerUniverse(type="manual", codes=["000001.SZ", "600000.SH", "601799.SH"]),
            indicators=[IndicatorRequest(id="ma", params={"windows": [2]})],
            factor_requests=[FactorRequest(id="ma", kind="indicator", params={"windows": [2]})],
            screening_rules=[
                ScreenerFilter(field="amount", operator=">", value=0),
                ScreenerFilter(field="close", operator=">", field_ref="ma2"),
            ],
            ranking_rules=[ScreenerSort(field="amount", direction="desc")],
            position_limits=PositionLimit(max_positions=5, max_weight_per_asset=0.2, cash_reserve=0.0),
            rebalance_frequency="daily",
            sell_policy="sell_if_not_selected",
            cash_policy="fully_invest_available_cash",
            warmup_days=60,
        )
