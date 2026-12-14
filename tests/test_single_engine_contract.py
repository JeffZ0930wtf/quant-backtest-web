from __future__ import annotations

import inspect

import pandas as pd
import pytest

from app.backtest.engine import BacktestEngine
from app.market.scope import AssetRef, MarketScope


ASSET = "etf:510300.SH"


def _api():
    parameters = list(inspect.signature(BacktestEngine.run).parameters.values())
    assert [parameter.name for parameter in parameters] == [
        "self",
        "strategy",
        "data",
        "scope",
        "initial_cash",
        "execution_policy",
        "progress",
    ]
    assert parameters[4].kind is inspect.Parameter.KEYWORD_ONLY
    assert parameters[5].kind is inspect.Parameter.KEYWORD_ONLY
    assert parameters[6].kind is inspect.Parameter.KEYWORD_ONLY

    from app.backtest.costs import TradeCost
    from app.backtest.data import DataRequirements, EngineData
    from app.backtest.orders import ExecutionPolicy
    from app.backtest.strategy import DecisionStrategy

    return DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy


def _data(frame: pd.DataFrame, engine_data_type):
    return engine_data_type(
        bars={ASSET: frame},
        series={},
        features={},
        selections={},
        provenance={},
    )


def _scope(start: str, end: str) -> MarketScope:
    return MarketScope(
        assets=[AssetRef.parse(ASSET)],
        start_date=start,
        end_date=end,
    )


def _policy(policy_type, cost_type):
    cost = cost_type(
        commission_bps=0,
        min_commission=0,
        stamp_duty_bps=0,
        slippage_bps=0,
        lot_size=1,
        allow_fractional=True,
    )
    return policy_type(cost=cost)


def test_close_target_fills_next_open_and_terminal_position_is_only_marked() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = pd.DataFrame(
        [
            {"trade_date": "20260102", "open": 10.0, "high": 12.0, "low": 9.0, "close": 11.0, "volume": 1000},
            {"trade_date": "20260105", "open": 20.0, "high": 21.0, "low": 19.0, "close": 20.0, "volume": 1000},
            {"trade_date": "20260106", "open": 100.0, "high": 102.0, "low": 99.0, "close": 100.0, "volume": 1000},
        ]
    )

    class EnterOnFirstClose(DecisionStrategy):
        key = "enter-on-close"
        label = "enter on close"

        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0)

        def on_bar(self, ctx):
            if ctx.trade_date == "20260102":
                ctx.target_weights({ASSET: 0.5})

    result = BacktestEngine().run(
        EnterOnFirstClose(),
        _data(bars, EngineData),
        _scope("20260102", "20260106"),
        initial_cash=1_000.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    assert [(trade.trade_date, trade.side, trade.price) for trade in result.trades] == [
        ("20260105", "buy", 20.0),
    ]
    assert [point.trade_date for point in result.equity_curve] == [
        "20260102",
        "20260105",
        "20260106",
    ]
    assert result.equity_curve[-1].value == pytest.approx(3_000.0)
    assert result.metrics.trade_count == 0


def test_current_equity_uses_only_visible_bar_and_keeps_terminal_holding_open() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = pd.DataFrame(
        [
            {"trade_date": "20260102", "open": 10.0, "high": 12.0, "low": 9.0, "close": 12.0, "volume": 1000},
            {"trade_date": "20260105", "open": 100.0, "high": 102.0, "low": 99.0, "close": 100.0, "volume": 1000},
        ]
    )

    class BuyAtStart(DecisionStrategy):
        key = "buy-at-start"
        label = "buy at start"

        def __init__(self):
            super().__init__()
            self.observations = []

        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0)

        def on_start(self, ctx):
            ctx.target_weights({ASSET: 1.0})

        def on_bar(self, ctx):
            self.observations.append((ctx.as_of, ctx.equity(), ctx.history(ASSET)["trade_date"].tolist()))

    strategy = BuyAtStart()
    result = BacktestEngine().run(
        strategy,
        _data(bars, EngineData),
        _scope("20260102", "20260105"),
        initial_cash=1_000.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    assert strategy.observations[0] == ("20260102", pytest.approx(1_200.0), ["20260102"])
    assert [(trade.trade_date, trade.side) for trade in result.trades] == [("20260102", "buy")]
    assert result.equity_curve[-1].value == pytest.approx(10_000.0)



def test_all_a_trades_and_screens_only_the_prepared_bar_universe() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    stock_a = "stock:000001.SZ"
    stock_b = "stock:600000.SH"
    bars = {
        key: pd.DataFrame([
            {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
            {"trade_date": "20260105", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        ])
        for key in (stock_a, stock_b)
    }

    class LocalScreener:
        def screen(self, as_of, expression, **kwargs):
            return [
                {"asset": stock_a, "score": 2},
                {"asset": stock_b, "score": 1},
                {"asset": "stock:000002.SZ", "score": 99},
            ]

    data = EngineData(bars=bars, series={}, features={}, selections={}, provenance={}, screener=LocalScreener())
    all_stock_scope = MarketScope(
        assets=[AssetRef.parse(stock_a), AssetRef.parse(stock_b)],
        start_date="20260102",
        end_date="20260105",
    )

    class AllLocalStocks(DecisionStrategy):
        key = "all-a"
        label = "all local stocks"

        def requirements(self):
            return DataRequirements(universe="all_a", assets=(), warmup_bars=0)

        def on_bar(self, ctx):
            if ctx.trade_date == "20260102":
                with pytest.raises(ValueError, match="after visible cutoff"):
                    ctx.screen("score > 0", as_of="20260105", universe="all_a")
                self.selected = [row["asset"] for row in ctx.screen("score > 0", universe="all_a")]
                ctx.target_weights({stock_a: 0.5, stock_b: 0.5})

    strategy = AllLocalStocks()
    result = BacktestEngine().run(
        strategy,
        data,
        all_stock_scope,
        initial_cash=1_000.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    assert strategy.selected == [stock_a, stock_b]
    assert {trade.asset.key for trade in result.trades} == {stock_a, stock_b}
    assert {asset.key for asset in result.scope.assets} == {stock_a, stock_b}



def test_explicit_scope_does_not_expand_to_extra_prepared_bars() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    other = "etf:512100.SH"
    bars = {
        key: pd.DataFrame([
            {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
            {"trade_date": "20260105", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        ])
        for key in (ASSET, other)
    }
    data = EngineData(bars=bars, series={}, features={}, selections={}, provenance={})

    class ExplicitOnly(DecisionStrategy):
        key = "explicit-only"
        label = "explicit only"

        def requirements(self):
            return DataRequirements(universe="explicit", assets=(), warmup_bars=0)

        def on_bar(self, ctx):
            if ctx.trade_date == "20260102":
                with pytest.raises(ValueError, match="outside the declared scope"):
                    ctx.buy(other, weight=0.5)
                ctx.target_weights({ASSET: 0.5})

    scope = _scope("20260102", "20260105")
    result = BacktestEngine().run(
        ExplicitOnly(),
        data,
        scope,
        initial_cash=1_000.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    assert {trade.asset.key for trade in result.trades} == {ASSET}
    assert {asset.key for asset in result.scope.assets} == {ASSET}


def test_explicit_scope_ignores_dates_from_outside_prepared_assets() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    extra_asset = "etf:512100.SH"
    bars = {
        ASSET: pd.DataFrame([
            {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
            {"trade_date": "20260105", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        ]),
        extra_asset: pd.DataFrame([
            {"trade_date": "20260103", "open": 50.0, "high": 50.2, "low": 49.8, "close": 50.0, "volume": 1000},
        ]),
    }

    class NoOrders(DecisionStrategy):
        key = "scope-only"
        label = "scope only"

        def requirements(self):
            return DataRequirements(universe="explicit", assets=(), warmup_bars=0)

        def on_bar(self, ctx):
            pass

    result = BacktestEngine().run(
        NoOrders(),
        EngineData(bars=bars, series={}, features={}, selections={}, provenance={}),
        _scope("20260102", "20260105"),
        initial_cash=1_000.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    assert [point.trade_date for point in result.equity_curve] == ["20260102", "20260105"]

def test_callback_defaults_preserve_on_bar_at_close_and_allow_open_only_subclasses() -> None:
    from app.backtest.strategy import DecisionStrategy

    assert hasattr(DecisionStrategy, "on_open")
    assert hasattr(DecisionStrategy, "on_close")

    class LegacyStrategy(DecisionStrategy):
        def __init__(self):
            super().__init__()
            self.calls = []
        def on_bar(self, ctx):
            self.calls.append("bar")

    class OpenOnlyStrategy(DecisionStrategy):
        def on_open(self, ctx):
            self.open_context = ctx

    legacy = LegacyStrategy()
    legacy.on_open(object())
    legacy.on_close(object())
    assert legacy.calls == ["bar"]

    open_only = OpenOnlyStrategy()
    context = object()
    open_only.on_open(context)
    open_only.on_close(object())
    assert open_only.open_context is context


def test_context_exposes_timing_orders_event_time_and_current_mark_contract() -> None:
    import inspect
    from app.backtest.context import StrategyContext

    method_names = ("buy", "sell", "target_weights", "stop", "orders", "price", "cancel_order")
    missing = [name for name in method_names if not hasattr(StrategyContext, name)]
    assert not missing, f"StrategyContext is missing {missing}"
    signatures = {name: inspect.signature(getattr(StrategyContext, name)) for name in method_names}
    assert str(signatures["buy"]) == (
        "(self, asset: 'Any', *, weight: 'float | None' = None, quantity: 'float | None' = None, "
        "book_id: 'str' = 'main', reason: 'str' = 'signal', timing: 'ExecutionTiming' = 'next_open', "
        "tif: 'TimeInForce' = 'GTC') -> 'str'"
    )
    assert str(signatures["sell"]) == (
        "(self, asset: 'Any', *, fraction: 'float' = 1.0, quantity: 'float | None' = None, "
        "book_id: 'str' = 'main', reason: 'str' = 'signal', timing: 'ExecutionTiming' = 'next_open', "
        "tif: 'TimeInForce' = 'GTC') -> 'str'"
    )
    assert "timing: 'ExecutionTiming' = 'next_open'" in str(signatures["target_weights"])
    assert "tif: 'TimeInForce' = 'GTC'" in str(signatures["target_weights"])
    assert str(signatures["orders"]) == (
        "(self, *, active_only: 'bool' = True, book_id: 'str | None' = None) -> 'tuple[OrderView, ...]'"
    )
    assert "-> 'float | None'" in str(signatures["price"])
    assert str(signatures["cancel_order"]) == "(self, order_id: 'str') -> 'None'"
