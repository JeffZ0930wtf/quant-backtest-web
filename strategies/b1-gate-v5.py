"""B1 闸门 v5。

可按历史成分和指数估值限制新仓及补仓，出池不强平。
市场准入使用 0AMV，默认单日或两日开闸，关闸后按参数撤单、减仓或清仓。
仅在有空位或补仓需求时按板块及生效日限定范围，再读 B1 名单。默认按交易日和种子随机选取。
入选还需通过独立买点。持有条件与技术卖点不依赖当日是否入选，卖出后当日不补回。
先处理市场退出，再判断个股止损、量价、影线、连续破线和持有期限。清仓优先于减仓。
市场全退默认次日收盘，个股退出默认当日收盘。成交后才更新减仓状态并释放持仓缓存。
"""

from __future__ import annotations

from typing import Any

from app.backtest.data import BarRequest, DataRequirements
from app.backtest.orders import BookSpec
from app.backtest.strategy import DecisionStrategy
from strategies.blocks._settings import checked_params, compose
from strategies.blocks.market.amv import MarketTiming, amv_controls
from strategies.blocks.market.valuation import VALUATION, ValuationGate
from strategies.blocks.universe.historical import HISTORICAL, stock_pools
from strategies.blocks.universe.stock_pool import STOCK_POOL, StockDirection
from strategies.blocks.selection.b1 import B1_FILTER, b1_candidates
from strategies.blocks.selection.ranking import RANKING, pick_candidates
from strategies.blocks.portfolio.entry.close_ma import ENTRY_MA, allow_entry
from strategies.blocks.portfolio.holding.minimum_gain import MINIMUM_GAIN, allow_hold
from strategies.blocks.portfolio.exit.amv_trim import AMV_TRIM, plan_market_exits
from strategies.blocks.portfolio.exit.b1_technical import TECHNICAL_EXITS, plan_stock_exits
from strategies.blocks.portfolio.allocation.equal_slots import EQUAL_SLOTS
from strategies.blocks.portfolio.allocation.b1_slots import fill_vacancies
from strategies.blocks.portfolio.b1_orders import B1Orders, SalePlan


KEY = "b1-gate-v5"
LABEL = 'B1'
_DEFAULTS, _UI = compose(
    market=[amv_controls(ma_first=True), VALUATION],
    direction=[HISTORICAL, STOCK_POOL],
    selection=[RANKING, B1_FILTER],
    portfolio=[EQUAL_SLOTS, ENTRY_MA, MINIMUM_GAIN, TECHNICAL_EXITS, AMV_TRIM],
)
_RETIRED = {
    "initial_cash": "initial capital is an engine run setting",
    "amv_path": "AMV is declared through portable DataRequirements",
    "calendar_path": "AMV calendar is declared through portable DataRequirements",
}


class B1GateV5DecisionStrategy(DecisionStrategy):
    key = KEY
    label = LABEL
    description = "B1 候选池配合 0AMV 入场、分层个股风控与仓位管理。"
    default_params = _DEFAULTS
    ui = _UI

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        super().__init__(checked_params(params, self.default_params, _RETIRED, "B1 v5"))
        if self.params["amv_exit_timing"] not in {"open", "close"}:
            raise ValueError("amv_exit_timing must be 'open' or 'close'")
        if not isinstance(self.params["amv_crash_same_day"], bool):
            raise ValueError("amv_crash_same_day must be a boolean; true affects every AMV exit signal")
        if self.param_int("max_positions", 3) <= 0:
            raise ValueError("max_positions must be positive")
        if self.param_int("hold_days", 999) < 0:
            raise ValueError("hold_days must be nonnegative")
        if self.param_int("ma_window", 10) <= 0:
            raise ValueError("ma_window must be positive")
        if self.param("amv_exit_mode", "full") not in {"full", "trim"}:
            raise ValueError("amv_exit_mode must be 'full' or 'trim'")
        if not 0.0 <= self.param_float("shadow_bear_trim", 0.6667) <= 1.0:
            raise ValueError("shadow_bear_trim must be between 0 and 1")
        if self.params["ranking"] not in ("score", "random") or int(self.params["entry_ma"]) < 0:
            raise ValueError("请检查 B1 排序方式或买入均线")

        self.timing = MarketTiming(self.params, ma_first=True)
        self.pools = stock_pools(self.params)
        self.valuation = ValuationGate(self.params)
        self.direction = StockDirection(self.params)
        self.orders = B1Orders()
        self._position_indicators = {}
        self._gate_open = False

    def requirements(self) -> DataRequirements:
        features = []
        if self.params["exclude_st"]:
            features.append("st_status")
        if self.params["mv_min"] > 0 or self.params["mv_max"] < 1e9:
            features.append("circ_mv")
        window = max(120, self.param_int("ma_window", 10), int(self.params["entry_ma"]))
        return DataRequirements(
            universe="all_a",
            price_source="warehouse",
            bars=BarRequest(("open", "high", "low", "close", "volume"), window),
            warmup_bars=window,
            series=("amv",),
            features=tuple(features),
            selection="b1",
            pools=self.pools, valuation_indices=self.valuation.indices,
        )

    def books(self) -> tuple[BookSpec, ...]:
        return (BookSpec("main", 1.0),)

    def select_candidates(self, ctx):
        members = ctx.universe("eligible") if self.pools else None
        return b1_candidates(ctx, self.direction, self.params, members)

    def allow_entry(self, ctx, row):
        return allow_entry(ctx, row["asset"], int(self.params["entry_ma"]))

    def _eligible_candidates(self, ctx):
        return [row for row in self.select_candidates(ctx) if self.allow_entry(ctx, row)]

    def _rank(self, candidates, slots, day):
        return pick_candidates(candidates, slots, day, self.params["ranking"], self.param_int("seed", 42))

    def allow_hold(self, ctx, rules, cumulative):
        return allow_hold(rules, cumulative, self.params, ctx.series("amv").index, ctx.trade_date)

    def on_bar(self, ctx):
        amv = ctx.series("amv")
        market = self.timing.update(amv, self._gate_open)
        self._gate_open = market.is_open
        self.orders.start_day(ctx, market.is_open)
        self.manage_positions(ctx, market, amv)

    def manage_positions(self, ctx, market, amv):
        positions = {position.asset: position for position in ctx.positions("main")}
        plan = SalePlan()
        plan_market_exits(ctx, positions, market, amv, self.params, self.orders, plan)
        if self.params["stock_exits"] or self.params["hold_days_enabled"]:
            plan_stock_exits(ctx, positions, self.params, self.orders.positions,
                             self._position_indicators, plan, self.allow_hold)

        # 先合并同一时点的卖出意图。未成交的卖单仍占用持仓名额。
        self.orders.submit_exits(ctx, positions, plan, lambda reason: self._full_exit_timing(reason, market.exit_reason))
        if market.is_open and self.valuation.allows(ctx):
            fill_vacancies(ctx, positions, plan, market, self.params, self.orders, self._eligible_candidates, self._rank)

    def _full_exit_timing(self, reason: str, amv_exit: str | None) -> str:
        if reason in {"amv_ma_break", "amv_stop", "amv_two_day"}:
            if self.params["amv_crash_same_day"] and amv_exit is not None:
                return "same_close"
            return "next_open" if self.params["amv_exit_timing"] == "open" else "next_close"
        return "same_close"

    def on_order(self, ctx, order):
        self.orders.on_order(order)

    def on_fill(self, ctx, fill):
        self.orders.on_fill(fill, float(self.params["opening_size"]))
        if fill.side != "buy" and fill.position_after <= 1e-9:
            self._position_indicators.pop(fill.asset, None)
