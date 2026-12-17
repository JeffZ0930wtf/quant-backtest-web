"""0AMV 多指数组合。

可选择指数研究或代表 ETF 实际上市区间。估值准入只限制新仓和信号补仓。
按固定权重订阅指数或 ETF，零权重不参与。0AMV 单日或两日涨幅开闸，可选首次开闸偏离控制。
均线筛选只约束新买。各分账用持仓最高收盘价判断回撤，开盘买入从首个收盘开始维护峰值。
急跌和两日退出优先于新买。破均线通常在次日开盘离场，同时触发峰值止损则在当日收盘离场。
分账模式不主动再平衡，日调仓模式使用统一账户。卖出后同日再入推迟至次日开盘。
"""

from __future__ import annotations

from typing import Any

from app.backtest.data import BarRequest, DataRequirements, PoolRequest
from app.backtest.strategy import DecisionStrategy
from strategies.blocks._settings import checked_params, compose
from strategies.blocks.market.amv import MarketTiming, amv_controls
from strategies.blocks.market.valuation import VALUATION, ValuationGate
from strategies.blocks.universe.fixed_indices import FIXED_INDICES, INDEX_ASSETS, FixedDirection, parse_sleeves, tradable_sleeves, tracking_expression
from strategies.blocks.selection.index_ma import INDEX_FILTER, select_indices
from strategies.blocks.portfolio.exit.peak_stop import PEAK_STOP, PeakStop
from strategies.blocks.portfolio.allocation.index_weights import INDEX_WEIGHTS, IndexWeights


KEY = "0AMV_multidx"
LABEL = '活跃市值多指数组合'
_DEFAULTS, _UI = compose(
    market=[amv_controls(), VALUATION],
    direction=[FIXED_INDICES],
    selection=[INDEX_FILTER],
    portfolio=[PEAK_STOP, INDEX_WEIGHTS],
)


class AmvV5PortfolioDecisionStrategy(DecisionStrategy):
    key = KEY
    label = LABEL
    description = "按 0AMV 信号管理中证 2000、500 与 300 指数仓位。"
    default_params = _DEFAULTS
    ui = _UI
    _retired_params = {
        "amv_path": "AMV/calendar files are now declared by portable data requirements",
        "calendar_path": "AMV/calendar files are now declared by portable data requirements",
        "amv_exit_timing": "AMV exit rules declare their own timing; there is no global timing override",
        "initial_cash": "initial capital is an engine run setting",
    }

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        super().__init__(checked_params(params, self.default_params, self._retired_params, "AMV"))
        if int(self.params["ma_window"]) < 1:
            raise ValueError("ma_window must be positive")
        if int(self.params["selection_ma"]) < 0:
            raise ValueError("指数筛选均线不能为负")
        self._gate_open = False
        self.timing = MarketTiming(self.params)
        self.valuation = ValuationGate(self.params)
        self._sleeves = tradable_sleeves(parse_sleeves(self.params["sleeves"]), self.params["instrument_mode"])
        self.direction = FixedDirection(self._sleeves, INDEX_ASSETS)
        self.pools = ()
        if self.params["instrument_mode"] == "etf":
            self.pools = (PoolRequest("listed", tracking_expression(self.direction.assets)),)
        self.peak_stop = PeakStop(self.params["peak_stop"])
        self.allocation = IndexWeights(self._sleeves, self.params["rebalance"])

    def requirements(self) -> DataRequirements:
        window = max(int(self.params["ma_window"]) + 2, 3, int(self.params["selection_ma"]))
        return DataRequirements(
            assets=self.direction.assets,
            pools=self.pools, valuation_indices=self.valuation.indices,
            universe="explicit",
            price_source="warehouse",
            bars=BarRequest(("close",), window),
            warmup_bars=window,
            series=() if self.timing.model == "always" else ("amv",),
        )

    def books(self):
        return self.allocation.books()

    def select_candidates(self, ctx):
        assets = self.direction.on_date(ctx.trade_date)
        if self.pools:
            listed = ctx.universe("listed")
            assets = tuple(asset for asset in assets if asset in listed)
        return select_indices(ctx, assets, int(self.params["selection_ma"]))

    def allow_entry(self, ctx, asset, market):
        return market.entry

    def allow_hold(self, ctx, position):
        # 默认允许一直持有，直至触发市场退出或峰值止损。出池不影响已有头寸。
        return True

    def on_close(self, ctx: Any) -> None:
        amv = ctx.series("amv") if self.timing.model != "always" else None
        market = self.timing.update(amv, self._gate_open)
        self._gate_open = market.is_open
        candidates = self.select_candidates(ctx) if market.entry and self.valuation.allows(ctx) else set()
        self.manage_positions(ctx, market, candidates)

    def manage_positions(self, ctx, market, candidates):
        positions = tuple(ctx.positions("main" if self.allocation.daily else None))
        stops = self.peak_stop.exits(ctx, positions)
        if market.exit_reason is not None:
            def resolve_exit(position):
                if market.exit_reason == "ma_break":
                    if position.asset in stops:
                        return "peak_stop", "same_close"
                    return "ma_break", "next_open"
                return market.exit_reason, "same_close"

            self.allocation.exit_market(ctx, positions, market.exit_reason, resolve_exit)
            return

        entries = {asset for asset in candidates if self.allow_entry(ctx, asset, market)}
        expired = {position.asset for position in positions if not self.allow_hold(ctx, position)}
        listed = ctx.universe("listed") if self.pools else None
        self.allocation.rebalance(ctx, positions, market, entries, stops, expired, listed=listed)

    def on_order(self, ctx, order):
        self.allocation.on_order(ctx, order)

    def on_fill(self, ctx, fill):
        self.peak_stop.on_fill(ctx, fill)
        self.allocation.on_fill(fill)

    def on_bar(self, ctx: Any) -> None:
        """Keep direct callers of the old callback on the explicit close path."""
        self.on_close(ctx)
