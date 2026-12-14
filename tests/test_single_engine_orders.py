from __future__ import annotations

import inspect

import pandas as pd
import pytest

from app.backtest.engine import BacktestEngine
from app.market.scope import AssetRef, MarketScope

A = "etf:510300.SH"
B = "etf:512100.SH"


def _api():
    parameters = list(inspect.signature(BacktestEngine.run).parameters)
    assert parameters == ["self", "strategy", "data", "scope", "initial_cash", "execution_policy", "progress"]
    from app.backtest.costs import TradeCost
    from app.backtest.data import DataRequirements, EngineData
    from app.backtest.orders import ExecutionPolicy
    from app.backtest.strategy import DecisionStrategy
    return DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy


def _bars(rows):
    return pd.DataFrame(rows)


def _data(frames, EngineData):
    return EngineData(bars=frames, series={}, features={}, selections={}, provenance={})


def _scope(assets, start="20260102", end="20260106"):
    return MarketScope(assets=[AssetRef.parse(asset) for asset in assets], start_date=start, end_date=end)


def _policy(ExecutionPolicy, TradeCost, *, lot_size=1, fractional=True, schedule=()):
    cost = TradeCost(
        commission_bps=0,
        min_commission=0,
        stamp_duty_bps=0,
        slippage_bps=0,
        lot_size=lot_size,
        allow_fractional=fractional,
    )
    return ExecutionPolicy(cost=cost, fee_schedule=schedule)


def test_positive_lower_target_sells_only_the_required_fraction() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = _bars([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260105", "open": 12.0, "high": 12.2, "low": 11.8, "close": 12.0, "volume": 1000},
    ])

    class Reduce(DecisionStrategy):
        key = "reduce"
        label = "reduce"

        def requirements(self):
            return DataRequirements(assets=(A,), warmup_bars=0)

        def on_start(self, ctx):
            ctx.target_weights({A: 1.0})

        def on_bar(self, ctx):
            if ctx.trade_date == "20260102":
                ctx.target_weights({A: 0.4})
            elif ctx.trade_date == "20260105":
                self.final_position = ctx.position(A)

    strategy = Reduce()
    result = BacktestEngine().run(strategy, _data({A: bars}, EngineData), _scope([A]), initial_cash=1_000.0,
                                  execution_policy=_policy(ExecutionPolicy, TradeCost))

    assert [(trade.side, trade.quantity, trade.trade_date) for trade in result.trades] == [
        ("buy", 100.0, "20260102"),
        ("sell", 60.0, "20260105"),
    ]
    assert strategy.final_position.quantity == pytest.approx(40.0)
    assert result.metrics.trade_count == 0


def test_target_rebalance_sells_before_buying_with_the_same_book_cash() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    data = _data(
        {
            A: _bars([
                {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
                {"trade_date": "20260105", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
                {"trade_date": "20260106", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
            ]),
            B: _bars([
                {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
                {"trade_date": "20260105", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
                {"trade_date": "20260106", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
            ]),
        },
        EngineData,
    )

    class Rotate(DecisionStrategy):
        key = "rotate"
        label = "rotate"

        def requirements(self):
            return DataRequirements(assets=(A, B), warmup_bars=0)

        def on_bar(self, ctx):
            if ctx.trade_date == "20260102":
                ctx.target_weights({A: 1.0})
            elif ctx.trade_date == "20260105":
                ctx.target_weights({B: 1.0})

    result = BacktestEngine().run(Rotate(), data, _scope([A, B]), initial_cash=1_000.0,
                                  execution_policy=_policy(ExecutionPolicy, TradeCost))

    last_day = [trade for trade in result.trades if trade.trade_date == "20260106"]
    assert [(trade.asset.key, trade.side) for trade in last_day] == [(A, "sell"), (B, "buy")]
    assert result.payload["account_snapshots"][-1]["cash"] == pytest.approx(0.0)


def test_missing_asset_bar_keeps_target_until_its_next_eligible_open() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    data = _data(
        {
            A: _bars([
                {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
                {"trade_date": "20260105", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
                {"trade_date": "20260106", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
            ]),
            B: _bars([
                {"trade_date": "20260102", "open": 20.0, "high": 20.2, "low": 19.8, "close": 20.0, "volume": 1000},
                {"trade_date": "20260106", "open": 20.0, "high": 20.2, "low": 19.8, "close": 20.0, "volume": 1000},
            ]),
        },
        EngineData,
    )

    class DelayedTarget(DecisionStrategy):
        key = "delayed"
        label = "delayed"

        def requirements(self):
            return DataRequirements(assets=(A, B), warmup_bars=0)

        def on_bar(self, ctx):
            if ctx.trade_date == "20260102":
                ctx.target_weights({B: 1.0})

    result = BacktestEngine().run(DelayedTarget(), data, _scope([A, B]), initial_cash=1_000.0,
                                  execution_policy=_policy(ExecutionPolicy, TradeCost))

    assert [(trade.trade_date, trade.asset.key, trade.side) for trade in result.trades] == [
        ("20260106", B, "buy")
    ]
    assert result.payload["pending_order_count"] == 0


@pytest.mark.parametrize(
    ("open_price", "low", "expected"),
    [(8.0, 7.0, 8.0), (10.0, 8.0, 9.0)],
)
def test_sell_stop_uses_open_on_gap_and_trigger_on_cross(open_price, low, expected) -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = _bars([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260105", "open": open_price, "high": 10.2, "low": low, "close": 9.0, "volume": 1000},
    ])

    class ArmedStop(DecisionStrategy):
        key = "stop"
        label = "stop"

        def requirements(self):
            return DataRequirements(assets=(A,), warmup_bars=0)

        def on_start(self, ctx):
            ctx.target_weights({A: 1.0})

        def on_bar(self, ctx):
            if ctx.trade_date == "20260102":
                ctx.stop(A, 9.0)

    result = BacktestEngine().run(ArmedStop(), _data({A: bars}, EngineData), _scope([A]), initial_cash=1_000.0,
                                  execution_policy=_policy(ExecutionPolicy, TradeCost))

    stop = [trade for trade in result.trades if trade.reason == "stop"]
    assert len(stop) == 1
    assert stop[0].trade_date == "20260105"
    assert stop[0].price == pytest.approx(expected)


def test_on_finish_is_read_only() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = _bars([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
    ])

    class FinishOrder(DecisionStrategy):
        key = "finish-order"
        label = "finish order"

        def requirements(self):
            return DataRequirements(assets=(A,), warmup_bars=0)

        def on_bar(self, ctx):
            pass

        def on_finish(self, ctx):
            with pytest.raises(RuntimeError, match="finish"):
                ctx.buy(A, quantity=1)
            self.finish_date = ctx.as_of

    strategy = FinishOrder()
    result = BacktestEngine().run(
        strategy,
        _data({A: bars}, EngineData),
        _scope([A], end="20260102"),
        initial_cash=1_000.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    assert strategy.finish_date == "20260102"
    assert result.trades == []

@pytest.mark.parametrize("invalid_open", [0.0, float("nan")])
def test_execution_requires_current_valid_open_even_when_valuation_can_carry(invalid_open) -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = _bars([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260105", "open": invalid_open, "high": 12.0, "low": 9.0, "close": 11.0, "volume": 1000},
        {"trade_date": "20260106", "open": 12.0, "high": 12.2, "low": 11.8, "close": 12.0, "volume": 1000},
    ])

    class QueueOnFirstClose(DecisionStrategy):
        key = "invalid-open"
        label = "invalid open"

        def requirements(self):
            return DataRequirements(assets=(A,), warmup_bars=0)

        def on_start(self, ctx):
            ctx.target_weights({A: 0.5})

        def on_bar(self, ctx):
            if ctx.trade_date == "20260102":
                ctx.sell(A)
                ctx.buy(A, quantity=10)

    result = BacktestEngine().run(
        QueueOnFirstClose(),
        _data({A: bars}, EngineData),
        _scope([A]),
        initial_cash=1_000.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    assert [(trade.trade_date, trade.side) for trade in result.trades] == [
        ("20260102", "buy"),
        ("20260106", "sell"),
        ("20260106", "buy"),
    ]
    assert result.payload["pending_order_count"] == 0


def test_whole_book_target_cancels_older_pending_direct_orders() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    data = _data(
        {
            A: _bars([
                {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
                {"trade_date": "20260105", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
                {"trade_date": "20260106", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
            ]),
            B: _bars([
                {"trade_date": "20260102", "open": 20.0, "high": 20.2, "low": 19.8, "close": 20.0, "volume": 1000},
                {"trade_date": "20260106", "open": 20.0, "high": 20.2, "low": 19.8, "close": 20.0, "volume": 1000},
            ]),
        },
        EngineData,
    )

    class ReplaceDirectIntent(DecisionStrategy):
        key = "replace-direct-intent"
        label = "replace direct intent"

        def requirements(self):
            return DataRequirements(assets=(A, B), warmup_bars=0)

        def on_bar(self, ctx):
            if ctx.trade_date == "20260102":
                ctx.buy(B, quantity=10)
            elif ctx.trade_date == "20260105":
                ctx.target_weights({})

    result = BacktestEngine().run(
        ReplaceDirectIntent(), data, _scope([A, B]), initial_cash=1_000.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    assert result.trades == []
    assert result.payload["pending_order_count"] == 0


def test_all_eligible_sells_precede_buys_across_pending_batches() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    data = _data(
        {
            A: _bars([
                {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
                {"trade_date": "20260105", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
                {"trade_date": "20260106", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
            ]),
            B: _bars([
                {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
                {"trade_date": "20260106", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
            ]),
        },
        EngineData,
    )

    class SellFundsPendingBuy(DecisionStrategy):
        key = "sell-funds-pending-buy"
        label = "sell funds pending buy"

        def requirements(self):
            return DataRequirements(assets=(A, B), warmup_bars=0)

        def on_start(self, ctx):
            ctx.target_weights({A: 1.0})

        def on_bar(self, ctx):
            if ctx.trade_date == "20260102":
                ctx.buy(B, quantity=100)
            elif ctx.trade_date == "20260105":
                ctx.sell(A, quantity=100)

    result = BacktestEngine().run(
        SellFundsPendingBuy(), data, _scope([A, B]), initial_cash=1_000.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    day_three = [trade for trade in result.trades if trade.trade_date == "20260106"]
    assert [(trade.asset.key, trade.side) for trade in day_three] == [(A, "sell"), (B, "buy")]
    assert result.payload["account_snapshots"][-1]["cash"] == pytest.approx(0.0)


def test_open_fill_is_independent_of_later_high_low_and_limit_direction() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()

    class BuyAtOpen(DecisionStrategy):
        key = "buy-open"
        label = "buy open"

        def requirements(self):
            return DataRequirements(assets=(A,), warmup_bars=1)

        def on_start(self, ctx):
            ctx.buy(A, quantity=1)

        def on_bar(self, ctx):
            pass

    def run(open_high, open_low):
        bars = _bars([
            {"trade_date": "20260101", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
            {"trade_date": "20260102", "open": 11.0, "high": open_high, "low": open_low, "close": 11.0, "volume": 1000},
        ])
        return BacktestEngine().run(
            BuyAtOpen(), _data({A: bars}, EngineData),
            MarketScope(assets=[AssetRef.parse(A)], start_date="20260102", end_date="20260102"),
            initial_cash=100.0,
            execution_policy=_policy(ExecutionPolicy, TradeCost),
        )

    one_price = run(11.0, 11.0)
    later_intraday_range = run(11.0, 10.5)

    assert len(one_price.trades) == len(later_intraday_range.trades) == 1
    assert one_price.trades[0].side == "buy"
    assert one_price.trades[0].price == later_intraday_range.trades[0].price == 11.0


def test_volume_zero_remains_the_daily_no_execution_liquidity_convention() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = _bars([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260105", "open": 11.0, "high": 11.2, "low": 10.8, "close": 11.0, "volume": 0},
        {"trade_date": "20260106", "open": 12.0, "high": 12.2, "low": 11.8, "close": 12.0, "volume": 1000},
    ])

    class WaitForLiquidity(DecisionStrategy):
        key = "volume-zero"
        label = "volume zero"

        def requirements(self):
            return DataRequirements(assets=(A,), warmup_bars=0)

        def on_bar(self, ctx):
            if ctx.trade_date == "20260102":
                ctx.buy(A, quantity=1)

    result = BacktestEngine().run(
        WaitForLiquidity(), _data({A: bars}, EngineData), _scope([A]), initial_cash=100.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    assert [(trade.trade_date, trade.side) for trade in result.trades] == [("20260106", "buy")]
    assert result.payload["pending_order_count"] == 0
    policy_view = result.payload["execution_policy"]
    assert policy_view["missing_volume"] == "allow"
    assert policy_view["zero_volume"] == "block"
    assert policy_view["assumptions"]["volume"] == "whole-session daily volume proxy"

@pytest.mark.parametrize("invalid_open", [0.0, -1.0, float("nan")])
def test_stop_waits_for_positive_current_open(invalid_open) -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = _bars([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260105", "open": invalid_open, "high": 9.0, "low": 8.0, "close": 8.0, "volume": 1000},
        {"trade_date": "20260106", "open": 8.0, "high": 9.0, "low": 7.0, "close": 8.0, "volume": 1000},
    ])

    class ProtectedPosition(DecisionStrategy):
        key = "invalid-stop-open"
        label = "invalid stop open"

        def requirements(self):
            return DataRequirements(assets=(A,), warmup_bars=0)

        def on_start(self, ctx):
            ctx.target_weights({A: 1.0})

        def on_bar(self, ctx):
            if ctx.trade_date == "20260102":
                ctx.stop(A, 9.0)

    result = BacktestEngine().run(
        ProtectedPosition(), _data({A: bars}, EngineData), _scope([A]),
        initial_cash=1_000.0, execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    stop_trades = [trade for trade in result.trades if trade.reason == "stop"]
    assert [(trade.trade_date, trade.price) for trade in stop_trades] == [("20260106", 8.0)]
    assert result.payload["pending_order_count"] == 0

def test_same_callback_dedup_keeps_distinct_timing_and_tif_orders() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = _bars([
        {"trade_date": "20260102", "open": 10.0, "high": 20.0, "low": 9.0, "close": 20.0, "volume": 1000},
    ])

    class IntentRules(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(A,), warmup_bars=0)

        def on_start(self, ctx):
            self.first = ctx.buy(A, quantity=1, reason="first")
            self.replacement = ctx.buy(A, quantity=2, reason="replacement")
            self.close_gtc = ctx.buy(A, quantity=3, reason="close_gtc", timing="next_close", tif="GTC")
            self.close_day = ctx.buy(A, quantity=4, reason="close_day", timing="next_close", tif="DAY")

    strategy = IntentRules()
    result = BacktestEngine().run(
        strategy,
        _data({A: bars}, EngineData),
        _scope([A], end="20260102"),
        initial_cash=1_000.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    orders = {order["order_id"]: order for order in result.payload["orders"]}
    assert orders[strategy.first]["status"] == "canceled"
    assert orders[strategy.first]["status_reason"] == "replaced"
    assert orders[strategy.replacement]["status"] == "filled"
    assert orders[strategy.close_gtc]["status"] == "filled"
    assert orders[strategy.close_day]["status"] == "filled"
    assert [(trade.reason, trade.quantity) for trade in result.trades] == [
        ("replacement", 2.0), ("close_gtc", 3.0), ("close_day", 4.0)
    ]

def test_order_ids_and_callback_commands_are_iterative_within_one_close_phase() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = _bars([
        {"trade_date": "20260102", "open": 10.0, "high": 99.0, "low": 1.0, "close": 20.0, "volume": 1000},
        {"trade_date": "20260105", "open": 30.0, "high": 100.0, "low": 2.0, "close": 40.0, "volume": 1000},
    ])

    class QueueStrategy(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(A,), warmup_bars=0)
        def __init__(self):
            super().__init__()
            self.events = []
            self.ids = {}
        def on_start(self, ctx):
            self.ids["seed"] = ctx.buy(A, quantity=1, reason="seed", timing="same_open")
            self.events.append(("returned", self.ids["seed"]))
        def on_order(self, ctx, order):
            self.events.append(("order", order.order_id, order.status, order.event_time.phase if hasattr(order, "event_time") else order.updated_at.phase))
        def on_fill(self, ctx, fill):
            self.events.append(("fill", fill.reason, fill.event_time.phase))
            if fill.reason == "seed":
                self.ids["exit"] = ctx.sell(A, quantity=1, reason="exit", timing="same_close")
                self.events.append(("queued", self.ids["exit"]))
            elif fill.reason == "exit":
                self.ids["readd"] = ctx.buy(A, quantity=1, reason="readd", timing="same_close")
                self.events.append(("queued", self.ids["readd"]))

    strategy = QueueStrategy()
    result = BacktestEngine().run(strategy, _data({A: bars}, EngineData), _scope([A]), initial_cash=1_000.0, execution_policy=_policy(ExecutionPolicy, TradeCost))

    assert strategy.events[0][0] == "returned"
    assert strategy.events[1][0:3] == ("order", strategy.ids["seed"], "submitted")
    fills = [event for event in strategy.events if event[0] == "fill"]
    assert fills == [("fill", "seed", "open"), ("fill", "exit", "close"), ("fill", "readd", "close")]
    assert strategy.ids == {key: value for key, value in strategy.ids.items()}
    assert len(set(strategy.ids.values())) == 3
    assert [(trade.side, trade.trade_date, trade.price) for trade in result.trades] == [
        ("buy", "20260102", 10.0), ("sell", "20260102", 20.0), ("buy", "20260102", 20.0)
    ]

def test_t1_buys_are_locked_until_the_next_engine_session() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = _bars([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260105", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
    ])
    policy = ExecutionPolicy(
        cost=TradeCost(commission_bps=0, min_commission=0, stamp_duty_bps=0,
                       slippage_bps=0, lot_size=1, allow_fractional=True),
        settlement="T1",
    )

    class ObserveSettlement(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(A,), warmup_bars=0)
        def on_start(self, ctx):
            ctx.buy(A, quantity=5, reason="seed", timing="same_open")
        def on_fill(self, ctx, fill):
            if fill.reason == "seed":
                self.sellable_at_buy_fill = ctx.position(A).sellable_quantity
        def on_open(self, ctx):
            if ctx.trade_date == "20260105":
                self.sellable_next_session = ctx.position(A).sellable_quantity

    strategy = ObserveSettlement()
    BacktestEngine().run(
        strategy, _data({A: bars}, EngineData), _scope([A], end="20260105"),
        initial_cash=1_000.0, execution_policy=policy,
    )

    assert strategy.sellable_at_buy_fill == 0.0
    assert strategy.sellable_next_session == 5.0


def test_gtc_lot_remainder_never_reexecutes_the_original_quantity() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = _bars([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260105", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
    ])
    policy = ExecutionPolicy(
        cost=TradeCost(commission_bps=0, min_commission=0, stamp_duty_bps=0,
                       slippage_bps=0, lot_size=100, allow_fractional=False),
    )

    class LotRemainder(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(A,), warmup_bars=0)
        def on_start(self, ctx):
            self.order_id = ctx.buy(A, quantity=150, reason="large_order", timing="next_open", tif="GTC")

    strategy = LotRemainder()
    result = BacktestEngine().run(
        strategy, _data({A: bars}, EngineData), _scope([A], end="20260105"),
        initial_cash=10_000.0, execution_policy=policy,
    )

    order = next(item for item in result.payload["orders"] if item["order_id"] == strategy.order_id)
    assert sum(trade.quantity for trade in result.trades) == 100.0
    assert (order["requested_quantity"], order["filled_quantity"], order["remaining_quantity"]) == (150.0, 100.0, 50.0)
    assert order["status"] == "rejected"
    assert order["status_reason"] == "zero_lot"


def test_target_parent_waits_for_every_target_asset_before_expanding_children() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    a_bars = _bars([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260105", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
    ])
    b_bars = _bars([
        {"trade_date": "20260105", "open": 20.0, "high": 20.2, "low": 19.8, "close": 20.0, "volume": 1000},
    ])

    class WaitForBoth(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(A, B), warmup_bars=0)
        def on_start(self, ctx):
            self.parent_id = ctx.target_weights({A: 0.5, B: 0.5}, reason="two_asset_target", timing="next_open")
        def on_close(self, ctx):
            if ctx.trade_date == "20260102":
                self.first_day_parent_status = next(
                    order.status for order in ctx.orders(active_only=False) if order.order_id == self.parent_id
                )
        def on_fill(self, ctx, fill):
            self.fills.append((fill.asset, fill.trade_date, fill.parent_order_id))

    strategy = WaitForBoth()
    strategy.fills = []
    result = BacktestEngine().run(
        strategy, _data({A: a_bars, B: b_bars}, EngineData), _scope([A, B], end="20260105"),
        initial_cash=1_000.0, execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    parent = next(item for item in result.payload["orders"] if item["order_id"] == strategy.parent_id)
    children = [item for item in result.payload["orders"] if item["parent_order_id"] == strategy.parent_id]
    assert strategy.first_day_parent_status != "filled"
    assert parent["status"] == "filled"
    assert {item["asset"] for item in children} == {A, B}
    assert {trade.trade_date for trade in result.trades} == {"20260105"}


def test_filled_stop_does_not_receive_a_canceled_terminal_reversal() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = _bars([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260105", "open": 10.0, "high": 10.0, "low": 8.0, "close": 9.0, "volume": 1000},
    ])

    class StopTerminal(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(A,), warmup_bars=0)
        def on_start(self, ctx):
            ctx.buy(A, quantity=10, reason="seed", timing="same_open")
            self.stop_id = ctx.stop(A, 9.0)
        def on_order(self, ctx, order):
            if order.order_id == self.stop_id:
                self.stop_statuses.append(order.status)

    strategy = StopTerminal()
    strategy.stop_statuses = []
    BacktestEngine().run(
        strategy, _data({A: bars}, EngineData), _scope([A], end="20260105"),
        initial_cash=1_000.0, execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    assert [status for status in strategy.stop_statuses if status in {"filled", "canceled", "rejected", "expired"}] == ["filled"]


@pytest.mark.parametrize(("terminal", "expected_sides"), [
    ("mark", ["buy"]),
    ("liquidate", ["buy", "sell"]),
])
def test_terminal_policy_marks_or_liquidates_through_the_daily_engine(terminal, expected_sides) -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = _bars([
        {"trade_date": "20260102", "open": 10.0, "high": 12.0, "low": 9.8, "close": 12.0, "volume": 1000},
    ])
    policy = ExecutionPolicy(
        cost=TradeCost(commission_bps=0, min_commission=0, stamp_duty_bps=0,
                       slippage_bps=0, lot_size=1, allow_fractional=True),
        terminal=terminal,
    )

    class HoldToEnd(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(A,), warmup_bars=0)
        def on_start(self, ctx):
            ctx.buy(A, quantity=10, reason="seed", timing="same_open")

    result = BacktestEngine().run(
        HoldToEnd(), _data({A: bars}, EngineData), _scope([A], end="20260102"),
        initial_cash=1_000.0, execution_policy=policy,
    )

    assert [trade.side for trade in result.trades] == expected_sides
    if terminal == "liquidate":
        assert result.payload["open_positions"] == []
        assert result.equity_curve[-1].value == 1_020.0
    else:
        assert result.payload["open_positions"][0]["quantity"] == 10.0
        assert result.equity_curve[-1].value == 1_020.0

def test_t1_partial_sell_retries_only_its_remaining_quantity() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = _bars([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260105", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260106", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
    ])
    policy = ExecutionPolicy(
        cost=TradeCost(commission_bps=0, min_commission=0, stamp_duty_bps=0,
                       slippage_bps=0, lot_size=1, allow_fractional=True),
        settlement="T1",
    )

    class PartialT1Sale(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(A,), warmup_bars=0)
        def on_start(self, ctx):
            ctx.buy(A, quantity=100, reason="seed", timing="same_open")
        def on_open(self, ctx):
            if ctx.trade_date == "20260105":
                ctx.buy(A, quantity=100, reason="new_shares", timing="same_open")
        def on_fill(self, ctx, fill):
            if fill.reason == "new_shares":
                self.sell_order_id = ctx.sell(A, quantity=150, reason="requested_sale", timing="same_open", tif="GTC")

    strategy = PartialT1Sale()
    result = BacktestEngine().run(
        strategy, _data({A: bars}, EngineData), _scope([A], end="20260106"),
        initial_cash=5_000.0, execution_policy=policy,
    )

    sale_trades = [trade for trade in result.trades if trade.reason == "requested_sale"]
    order = next(item for item in result.payload["orders"] if item["order_id"] == strategy.sell_order_id)
    assert [(trade.trade_date, trade.quantity) for trade in sale_trades] == [("20260105", 100.0), ("20260106", 50.0)]
    assert (order["requested_quantity"], order["filled_quantity"], order["remaining_quantity"]) == (150.0, 150.0, 0.0)
    assert order["status"] == "filled"
    assert result.payload["open_positions"][0]["quantity"] == 50.0


@pytest.mark.parametrize(("mode", "expected_quantity", "expected_status", "expected_reason"), [
    ("resize", 50.0, "canceled", "cash_unfunded"),
    ("reject", 0.0, "rejected", "insufficient_cash"),
])
def test_insufficient_cash_resize_and_reject_are_recorded(mode, expected_quantity, expected_status, expected_reason) -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = _bars([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
    ])
    policy = ExecutionPolicy(
        cost=TradeCost(commission_bps=0, min_commission=0, stamp_duty_bps=0,
                       slippage_bps=0, lot_size=1, allow_fractional=True),
        insufficient_cash=mode,
    )

    class CashBoundary(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(A,), warmup_bars=0)
        def on_start(self, ctx):
            self.order_id = ctx.buy(A, quantity=100, reason="cash_test", timing="same_open")

    strategy = CashBoundary()
    result = BacktestEngine().run(
        strategy, _data({A: bars}, EngineData), _scope([A], end="20260102"),
        initial_cash=500.0, execution_policy=policy,
    )

    order = next(item for item in result.payload["orders"] if item["order_id"] == strategy.order_id)
    assert sum(trade.quantity for trade in result.trades) == expected_quantity
    assert order["status"] == expected_status
    assert order["status_reason"] == expected_reason


def test_day_expires_on_first_eligible_session_without_a_bar_while_gtc_retries_open() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    a_bars = _bars([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260106", "open": 11.0, "high": 11.2, "low": 10.8, "close": 11.0, "volume": 1000},
    ])
    b_bars = _bars([
        {"trade_date": date, "open": 20.0, "high": 20.2, "low": 19.8, "close": 20.0, "volume": 1000}
        for date in ("20260102", "20260105", "20260106")
    ])

    class RetryByTif(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(A, B), warmup_bars=0)
        def on_close(self, ctx):
            if ctx.trade_date == "20260102":
                self.day_id = ctx.buy(A, quantity=1, reason="day_order", timing="next_open", tif="DAY")
                self.gtc_id = ctx.buy(A, quantity=1, reason="gtc_order", timing="next_open", tif="GTC")

    strategy = RetryByTif()
    result = BacktestEngine().run(
        strategy, _data({A: a_bars, B: b_bars}, EngineData), _scope([A, B], end="20260106"),
        initial_cash=1_000.0, execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    orders = {item["order_id"]: item for item in result.payload["orders"]}
    assert (orders[strategy.day_id]["status"], orders[strategy.day_id]["status_reason"]) == ("expired", "day_expired")
    assert orders[strategy.gtc_id]["status"] == "filled"
    assert [(trade.trade_date, trade.reason) for trade in result.trades] == [("20260106", "gtc_order")]


def test_target_parent_aggregates_a_rejected_child_instead_of_reporting_filled() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    a_bars = _bars([{"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000}])
    b_bars = _bars([{"trade_date": "20260102", "open": 20.0, "high": 20.2, "low": 19.8, "close": 20.0, "volume": 1000}])
    policy = ExecutionPolicy(
        cost=TradeCost(commission_bps=0, min_commission=5, stamp_duty_bps=0,
                       slippage_bps=0, lot_size=1, allow_fractional=True),
        insufficient_cash="reject",
    )

    class MixedTarget(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(A, B), warmup_bars=0)
        def on_start(self, ctx):
            self.parent_id = ctx.target_weights({A: 0.5, B: 0.5}, reason="mixed_target", timing="same_open")

    strategy = MixedTarget()
    result = BacktestEngine().run(
        strategy, _data({A: a_bars, B: b_bars}, EngineData), _scope([A, B], end="20260102"),
        initial_cash=1_000.0, execution_policy=policy,
    )

    orders = result.payload["orders"]
    parent = next(item for item in orders if item["order_id"] == strategy.parent_id)
    children = [item for item in orders if item["parent_order_id"] == strategy.parent_id]
    assert parent["status"] == "rejected"
    assert parent["status_reason"] == "child_outcomes:rejected:insufficient_cash"
    assert sorted(item["status"] for item in children) == ["filled", "rejected"]


@pytest.mark.parametrize("constraint", ["t1", "missing_close", "zero_volume"])
def test_terminal_liquidation_keeps_constrained_remainder_with_a_terminal_order(constraint) -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    first = {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000}
    last = {"trade_date": "20260105", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000}
    if constraint == "missing_close":
        last["close"] = float("nan")
    elif constraint == "zero_volume":
        last["volume"] = 0
    bars = _bars([first] if constraint == "t1" else [first, last])
    policy = ExecutionPolicy(
        cost=TradeCost(commission_bps=0, min_commission=0, stamp_duty_bps=0,
                       slippage_bps=0, lot_size=1, allow_fractional=True),
        settlement="T1" if constraint == "t1" else "T0",
        terminal="liquidate",
    )

    class ConstrainedTerminal(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(A,), warmup_bars=0)
        def on_start(self, ctx):
            ctx.buy(A, quantity=10, reason="seed", timing="same_open")

    result = BacktestEngine().run(
        ConstrainedTerminal(), _data({A: bars}, EngineData), _scope([A], end="20260102" if constraint == "t1" else "20260105"),
        initial_cash=1_000.0, execution_policy=policy,
    )

    terminal = next(item for item in result.payload["orders"] if item["reason"] == "terminal_liquidation")
    assert terminal["status"] == "expired"
    assert terminal["status_reason"].startswith("terminal_unfilled:")
    assert result.payload["open_positions"][0]["quantity"] == 10.0
    assert [trade.side for trade in result.trades] == ["buy"]

def test_end_of_backtest_expires_unavailable_gtc_intents_even_in_mark_mode() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = _bars([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
    ])

    class LastCloseIntent(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(A,), warmup_bars=0)
        def on_close(self, ctx):
            self.order_id = ctx.buy(A, quantity=1, reason="after_close", timing="next_open", tif="GTC")

    strategy = LastCloseIntent()
    result = BacktestEngine().run(
        strategy, _data({A: bars}, EngineData), _scope([A], end="20260102"),
        initial_cash=1_000.0, execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    order = next(item for item in result.payload["orders"] if item["order_id"] == strategy.order_id)
    assert (order["status"], order["status_reason"]) == ("expired", "end_of_backtest")
    assert result.payload["pending_order_count"] == 0


def test_day_target_children_expire_before_parent_and_parent_stays_terminal() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    a_bars = _bars([{"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 0}])
    b_bars = _bars([{"trade_date": "20260102", "open": 20.0, "high": 20.2, "low": 19.8, "close": 20.0, "volume": 0}])
    policy = ExecutionPolicy(
        cost=TradeCost(commission_bps=0, min_commission=0, stamp_duty_bps=0,
                       slippage_bps=0, lot_size=1, allow_fractional=True),
    )

    class DayTarget(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(A, B), warmup_bars=0)
        def on_start(self, ctx):
            self.parent_id = ctx.target_weights({A: 0.5, B: 0.5}, timing="same_open", tif="DAY")

    strategy = DayTarget()
    result = BacktestEngine().run(
        strategy, _data({A: a_bars, B: b_bars}, EngineData), _scope([A, B], end="20260102"),
        initial_cash=1_000.0, execution_policy=policy,
    )

    orders = result.payload["orders"]
    parent = next(item for item in orders if item["order_id"] == strategy.parent_id)
    children = [item for item in orders if item["parent_order_id"] == strategy.parent_id]
    assert parent["status"] == "expired"
    assert parent["status_reason"].startswith("child_outcomes:expired:")
    assert len(children) == 2
    assert {item["status"] for item in children} == {"expired"}
    assert result.payload["pending_order_count"] == 0
