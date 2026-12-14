from __future__ import annotations

import inspect

import pandas as pd
import pytest

from app.backtest.engine import BacktestEngine
from app.market.scope import AssetRef, MarketScope

ASSET = "etf:510300.SH"


def test_daily_date_validation_reuses_a_bounded_canonical_token_cache() -> None:
    from app.backtest import data

    normalize = data._validated_daily_date_token
    normalize.cache_clear()
    try:
        assert normalize.cache_parameters()["maxsize"] == 32768
        assert data.normalize_daily_date("2026-01-02") == "20260102"
        assert normalize.cache_info().currsize == 1
        assert data.normalize_daily_date(20260102) == "20260102"
        assert normalize.cache_info().hits == 1

        with pytest.raises(ValueError, match="intraday timestamps"):
            data.normalize_daily_date("20260102153000")
        with pytest.raises(ValueError, match="intraday timestamps"):
            data.normalize_daily_date(pd.Timestamp("2026-01-02 00:00:00.000000001"))
        with pytest.raises(ValueError, match="intraday timestamps"):
            data.normalize_daily_date("20260230")
        assert normalize.cache_info().currsize == 1
    finally:
        normalize.cache_clear()


def _api():
    parameters = list(inspect.signature(BacktestEngine.run).parameters.values())
    assert [parameter.name for parameter in parameters] == [
        "self", "strategy", "data", "scope", "initial_cash", "execution_policy", "progress"
    ]
    assert parameters[6].kind is inspect.Parameter.KEYWORD_ONLY
    from app.backtest.costs import TradeCost
    from app.backtest.data import DataRequirements, EngineData
    from app.backtest.orders import ExecutionPolicy
    from app.backtest.strategy import DecisionStrategy
    return DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy


def _scope() -> MarketScope:
    return MarketScope(
        assets=[AssetRef.parse(ASSET)],
        start_date="20260102",
        end_date="20260105",
    )


def _data(frame: pd.DataFrame, EngineData, **kwargs):
    return EngineData(
        bars={ASSET: frame},
        series=kwargs.get("series", {}),
        features=kwargs.get("features", {}),
        selections=kwargs.get("selections", {}),
        provenance={},
    )


def _policy(ExecutionPolicy, TradeCost):
    return ExecutionPolicy(
        cost=TradeCost(
            commission_bps=0,
            min_commission=0,
            stamp_duty_bps=0,
            slippage_bps=0,
            lot_size=1,
            allow_fractional=True,
        )
    )


def test_on_start_sees_warmup_only_and_its_order_can_fill_first_open() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = pd.DataFrame(
        [
            {"trade_date": "20251230", "open": 7.0, "high": 8.0, "low": 6.0, "close": 7.0, "volume": 1000},
            {"trade_date": "20260101", "open": 8.0, "high": 9.0, "low": 7.0, "close": 8.0, "volume": 1000},
            {"trade_date": "20260102", "open": 10.0, "high": 12.0, "low": 9.0, "close": 11.0, "volume": 1000},
            {"trade_date": "20260105", "open": 12.0, "high": 13.0, "low": 11.0, "close": 12.0, "volume": 1000},
        ]
    )

    class StartOrder(DecisionStrategy):
        key = "start-order"
        label = "start order"

        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=1)

        def on_start(self, ctx):
            self.start_view = (ctx.trade_date, ctx.as_of, ctx.history(ASSET)["trade_date"].tolist())
            ctx.target_weights({ASSET: 0.5})

        def on_bar(self, ctx):
            pass

    strategy = StartOrder()
    result = BacktestEngine().run(
        strategy,
        _data(bars, EngineData),
        _scope(),
        initial_cash=1_000.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    assert strategy.start_view == ("20260102", "20260101", ["20260101"])
    assert [(trade.trade_date, trade.side, trade.price) for trade in result.trades] == [
        ("20260102", "buy", 10.0)
    ]
    assert result.equity_curve[0].trade_date == "20260102"


def test_fill_callback_can_queue_next_phase_without_exposing_current_bar() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = pd.DataFrame(
        [
            {"trade_date": "20251230", "open": 7.0, "high": 8.0, "low": 6.0, "close": 7.0, "volume": 1000},
            {"trade_date": "20260101", "open": 8.0, "high": 9.0, "low": 7.0, "close": 8.0, "volume": 1000},
            {"trade_date": "20260102", "open": 10.0, "high": 30.0, "low": 5.0, "close": 20.0, "volume": 1000},
            {"trade_date": "20260105", "open": 12.0, "high": 13.0, "low": 11.0, "close": 12.0, "volume": 1000},
        ]
    )

    class ObserveFill(DecisionStrategy):
        key = "observe-fill"
        label = "observe fill"

        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=1)

        def on_start(self, ctx):
            self.parent_order_id = ctx.target_weights({ASSET: 0.5})

        def on_fill(self, ctx, fill):
            if fill.reason != "target":
                return
            self.fill_view = (ctx.as_of, ctx.history(ASSET)["trade_date"].tolist(), fill.trade_date)
            self.fill_equity = ctx.equity()
            history = ctx.history(ASSET)
            history.loc[0, "close"] = 999.0
            self.callback_order_id = ctx.buy(ASSET, quantity=1, reason="callback", timing="same_close")

        def on_bar(self, ctx):
            pass

    strategy = ObserveFill()
    result = BacktestEngine().run(
        strategy,
        _data(bars, EngineData),
        _scope(),
        initial_cash=1_000.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    assert strategy.fill_view == ("20260101", ["20260101"], "20260102")
    assert strategy.fill_equity == pytest.approx(1_000.0)
    assert strategy.callback_order_id
    assert [(trade.reason, trade.price, trade.quantity) for trade in result.trades] == [
        ("target", 10.0, 50.0), ("callback", 20.0, 1.0)
    ]
    assert result.equity_curve[0].value == pytest.approx(1_500.0)
    assert bars.loc[1, "close"] == 8.0

def test_callbacks_receive_detached_history_and_future_as_of_is_rejected() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = pd.DataFrame(
        [
            {"trade_date": "20251230", "open": 7.0, "high": 8.0, "low": 6.0, "close": 7.0, "volume": 1000},
            {"trade_date": "20260101", "open": 8.0, "high": 9.0, "low": 7.0, "close": 8.0, "volume": 1000},
            {"trade_date": "20260102", "open": 10.0, "high": 12.0, "low": 9.0, "close": 11.0, "volume": 1000},
            {"trade_date": "20260105", "open": 12.0, "high": 13.0, "low": 11.0, "close": 12.0, "volume": 1000},
        ]
    )
    series = {"amv": pd.Series([1.0, 2.0, 999.0], index=["20260101", "20260102", "20260105"])}
    features = {
        "daily_basic": pd.DataFrame(
            [
                {"trade_date": "20260101", "asset": ASSET, "pe": 10.0},
                {"trade_date": "20260102", "asset": ASSET, "pe": 20.0},
                {"trade_date": "20260105", "asset": ASSET, "pe": 999.0},
            ]
        )
    }
    selections = {
        "b1": pd.DataFrame(
            [
                {"trade_date": "20260101", "asset": ASSET, "rank": 1},
                {"trade_date": "20260102", "asset": ASSET, "rank": 2},
                {"trade_date": "20260105", "asset": ASSET, "rank": 99},
            ]
        )
    }

    class InspectViews(DecisionStrategy):
        key = "inspect-views"
        label = "inspect views"

        def requirements(self):
            return DataRequirements(
                assets=(ASSET,),
                warmup_bars=1,
                series=("amv",),
                features=("daily_basic",),
                selection="b1",
            )

        def on_bar(self, ctx):
            if ctx.trade_date == "20260102":
                self.views = (
                    ctx.as_of,
                    ctx.history(ASSET)["trade_date"].tolist(),
                    ctx.series("amv").tolist(),
                    ctx.feature("daily_basic", ASSET),
                    ctx.selection()[0]["rank"],
                )
                history = ctx.history(ASSET)
                history.loc[1, "close"] = 777.0
                returned_series = ctx.series("amv")
                returned_series.iloc[-1] = 777.0
                returned_feature = ctx.feature("daily_basic", ASSET)
                returned_feature["pe"] = 777.0
                returned_selection = ctx.selection()
                returned_selection[0]["rank"] = 777
                with pytest.raises(ValueError):
                    ctx.selection(as_of="20260105")

    strategy = InspectViews()
    BacktestEngine().run(
        strategy,
        _data(bars, EngineData, series=series, features=features, selections=selections),
        _scope(),
        initial_cash=1_000.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    assert bars.loc[2, "close"] == 11.0
    assert series["amv"].loc["20260102"] == 2.0
    assert features["daily_basic"].loc[1, "pe"] == 20.0
    assert selections["b1"].loc[1, "rank"] == 2
    assert strategy.views == (
        "20260102",
        ["20260101", "20260102"],
        [1.0, 2.0],
        {"trade_date": "20260102", "asset": ASSET, "pe": 20.0},
        2,
    )











def test_appending_future_bars_does_not_change_a_fixed_scope_prefix() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    base_rows = [
        {"trade_date": "20260102", "open": 10.0, "high": 12.0, "low": 9.0, "close": 11.0, "volume": 1000},
        {"trade_date": "20260105", "open": 12.0, "high": 13.0, "low": 11.0, "close": 12.0, "volume": 1000},
    ]
    extended_rows = base_rows + [
        {"trade_date": "20260106", "open": 500.0, "high": 600.0, "low": 400.0, "close": 550.0, "volume": 1000}
    ]

    class BuyOnce(DecisionStrategy):
        key = "prefix"
        label = "prefix"

        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0)

        def on_bar(self, ctx):
            if ctx.trade_date == "20260102":
                ctx.target_weights({ASSET: 0.5})

    def run(rows):
        return BacktestEngine().run(
            BuyOnce(),
            _data(pd.DataFrame(rows), EngineData),
            _scope(),
            initial_cash=1_000.0,
            execution_policy=_policy(ExecutionPolicy, TradeCost),
        )

    base = run(base_rows)
    extended = run(extended_rows)

    assert base.equity_curve == extended.equity_curve
    assert base.trades == extended.trades



def test_selection_is_a_daily_signal_not_a_forward_filled_feature() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = pd.DataFrame([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260105", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
    ])
    selections = {"b1": pd.DataFrame([{"trade_date": "20260102", "asset": ASSET, "rank": 1}])}

    class DailySelection(DecisionStrategy):
        key = "daily-selection"
        label = "daily selection"

        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0, selection="b1")

        def on_bar(self, ctx):
            self.current = ctx.selection()
            if ctx.trade_date == "20260105":
                self.explicit_previous = ctx.selection(as_of="20260102")

    strategy = DailySelection()
    BacktestEngine().run(
        strategy,
        EngineData(bars={ASSET: bars}, series={}, features={}, selections=selections, provenance={}),
        _scope(),
        initial_cash=1_000.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    assert strategy.current == []
    assert strategy.explicit_previous == [{"trade_date": "20260102", "asset": ASSET, "rank": 1}]


def test_explicit_as_of_is_rejected_before_any_visible_date() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = pd.DataFrame([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260105", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
    ])
    selections = {"b1": pd.DataFrame([
        {"trade_date": "20260102", "asset": ASSET, "rank": 1},
    ])}

    class Screener:
        def __init__(self):
            self.calls = []

        def screen(self, as_of, expression, **kwargs):
            self.calls.append(as_of)
            return []

    screener = Screener()

    class NoWarmupRead(DecisionStrategy):
        key = "no-warmup-read"
        label = "no warmup read"

        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0, selection="b1")

        def on_start(self, ctx):
            with pytest.raises(ValueError, match="visible cutoff"):
                ctx.selection(as_of="20260102")
            with pytest.raises(ValueError, match="visible cutoff"):
                ctx.screen("rank > 0", as_of="20260102")

        def on_bar(self, ctx):
            pass

    result = BacktestEngine().run(
        NoWarmupRead(),
        EngineData(bars={ASSET: bars}, series={}, features={}, selections=selections,
                   provenance={}, screener=screener),
        MarketScope(assets=[AssetRef.parse(ASSET)], start_date="20260102", end_date="20260105"),
        initial_cash=1_000.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    assert screener.calls == []
    assert result.payload["screen_calls"] == []
    assert result.trades == []


def test_each_fill_callback_sees_ledger_at_its_own_event() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = pd.DataFrame([
        {"trade_date": "20260102", "open": 10.0, "high": 11.0, "low": 8.0, "close": 9.0, "volume": 1000},
    ])

    class BuyThenStop(DecisionStrategy):
        key = "buy-then-stop"
        label = "buy then stop"

        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0)

        def on_start(self, ctx):
            ctx.buy(ASSET, quantity=100)
            ctx.stop(ASSET, 9.0)

        def on_fill(self, ctx, fill):
            position = ctx.position(ASSET)
            self.events.append((
                fill.reason,
                ctx.cash(),
                position.quantity if position else 0.0,
                ctx.equity(),
            ))

        def on_bar(self, ctx):
            pass

    strategy = BuyThenStop()
    strategy.events = []
    result = BacktestEngine().run(
        strategy,
        _data(bars, EngineData),
        MarketScope(assets=[AssetRef.parse(ASSET)], start_date="20260102", end_date="20260102"),
        initial_cash=1_000.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    assert [event[0] for event in strategy.events] == ["signal", "stop"]
    assert strategy.events[0][1:3] == (0.0, 100.0)
    assert strategy.events[0][3] == pytest.approx(1_000.0)
    assert strategy.events[1][1:3] == (900.0, 0.0)
    assert strategy.events[1][3] == pytest.approx(900.0)
    assert [(trade.side, trade.reason) for trade in result.trades] == [("buy", "signal"), ("sell", "stop")]


def test_stop_fill_price_marks_same_asset_across_books_only_after_stop_event() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    from app.backtest.orders import BookSpec

    bars = pd.DataFrame([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260105", "open": 10.0, "high": 10.0, "low": 8.0, "close": 9.0, "volume": 1000},
    ])
    series = {"amv": pd.Series([1.0, 999.0], index=["20260102", "20260105"])}
    policy = ExecutionPolicy(
        cost=TradeCost(
            commission_bps=0,
            min_commission=0,
            stamp_duty_bps=0,
            slippage_bps=0,
            lot_size=1,
            allow_fractional=True,
        ),
        books=(BookSpec("a", 0.5), BookSpec("b", 0.5)),
    )

    class TwoBookStop(DecisionStrategy):
        key = "two-book-stop-mark"
        label = "two book stop mark"

        def books(self):
            return (BookSpec("a", 0.5), BookSpec("b", 0.5))

        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0, series=("amv",))

        def on_start(self, ctx):
            ctx.target_weights({ASSET: 1.0}, book_id="a")
            ctx.target_weights({ASSET: 1.0}, book_id="b")
            ctx.stop(ASSET, 9.0, book_id="a")

        def on_fill(self, ctx, fill):
            self.events.append((
                ctx.trade_date,
                fill.reason,
                ctx.as_of,
                ctx.series("amv").tolist(),
                ctx.equity(),
            ))

        def on_bar(self, ctx):
            pass

    strategy = TwoBookStop()
    strategy.events = []
    result = BacktestEngine().run(
        strategy,
        _data(bars, EngineData, series=series),
        MarketScope(assets=[AssetRef.parse(ASSET)], start_date="20260102", end_date="20260105"),
        initial_cash=1_000.0,
        execution_policy=policy,
    )

    open_callbacks = [event for event in strategy.events if event[0] == "20260102"]
    stop_callbacks = [event for event in strategy.events if event[1] == "stop"]
    assert [event[4] for event in open_callbacks] == [1_000.0, 1_000.0]
    assert [(event[2], event[3]) for event in open_callbacks] == [(None, []), (None, [])]
    assert stop_callbacks == [("20260105", "stop", "20260102", [1.0], 900.0)]
    assert result.payload["account_snapshots"][-1]["equity"] == pytest.approx(900.0)


def test_consecutive_stop_callbacks_keep_prior_raw_marks_across_assets_and_books() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    from app.backtest.orders import BookSpec

    second_asset = "etf:512100.SH"
    a_bars = pd.DataFrame([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260105", "open": 10.0, "high": 10.0, "low": 8.0, "close": 9.0, "volume": 1000},
    ])
    b_bars = pd.DataFrame([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260105", "open": 10.0, "high": 10.0, "low": 7.0, "close": 8.0, "volume": 1000},
    ])
    policy = ExecutionPolicy(
        cost=TradeCost(commission_bps=0, min_commission=0, stamp_duty_bps=0,
                       slippage_bps=0, lot_size=1, allow_fractional=True),
        books=(BookSpec("a", 0.5), BookSpec("b", 0.5)),
    )

    class ConsecutiveStops(DecisionStrategy):
        key = "consecutive-stop-marks"
        label = "consecutive stop marks"

        def books(self):
            return (BookSpec("a", 0.5), BookSpec("b", 0.5))

        def requirements(self):
            return DataRequirements(assets=(ASSET, second_asset), warmup_bars=0)

        def on_start(self, ctx):
            weights = {ASSET: 0.5, second_asset: 0.5}
            ctx.target_weights(weights, book_id="a")
            ctx.target_weights(weights, book_id="b")

        def on_bar(self, ctx):
            if ctx.trade_date == "20260102":
                ctx.stop(ASSET, 9.0, book_id="a")
                ctx.stop(second_asset, 8.0, book_id="a")

        def on_fill(self, ctx, fill):
            if fill.reason == "stop":
                self.events.append((
                    fill.asset,
                    ctx.equity(),
                    ctx.position(ASSET, "b").last_price,
                    ctx.position(second_asset, "b").last_price,
                ))

    strategy = ConsecutiveStops()
    strategy.events = []
    result = BacktestEngine().run(
        strategy,
        EngineData(bars={ASSET: a_bars, second_asset: b_bars}, series={}, features={}, selections={}, provenance={}),
        MarketScope(assets=[AssetRef.parse(ASSET), AssetRef.parse(second_asset)], start_date="20260102", end_date="20260105"),
        initial_cash=2_000.0,
        execution_policy=policy,
    )

    assert strategy.events == [
        (ASSET, 1_900.0, 9.0, 10.0),
        (second_asset, 1_700.0, 9.0, 8.0),
    ]
    assert result.payload["account_snapshots"][-1]["equity"] == pytest.approx(1_700.0)


def test_buy_fill_equity_and_position_mark_use_raw_open_under_exact_daily_model() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = pd.DataFrame([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
    ])
    policy = ExecutionPolicy(cost=TradeCost(commission_bps=0, min_commission=0, stamp_duty_bps=0,
                                            slippage_bps=0, lot_size=1, allow_fractional=True))

    class ExactBuy(DecisionStrategy):
        key = "exact-buy-mark"
        label = "exact buy mark"

        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0)

        def on_start(self, ctx):
            ctx.buy(ASSET, quantity=50)

        def on_fill(self, ctx, fill):
            position = ctx.position(ASSET)
            self.event = (fill.price, ctx.cash(), position.entry_price, position.last_price, ctx.equity())

        def on_bar(self, ctx):
            pass

    strategy = ExactBuy()
    result = BacktestEngine().run(
        strategy,
        EngineData(bars={ASSET: bars}, series={}, features={}, selections={}, provenance={}),
        MarketScope(assets=[AssetRef.parse(ASSET)], start_date="20260102", end_date="20260102"),
        initial_cash=1_000.0,
        execution_policy=policy,
    )

    assert strategy.event == (10.0, 500.0, 10.0, 10.0, 1_000.0)
    assert result.trades[0].price == pytest.approx(10.0)

def test_stop_fill_uses_trigger_price_and_marks_remaining_book_at_raw_close() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    from app.backtest.orders import BookSpec

    bars = pd.DataFrame([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260105", "open": 10.0, "high": 10.0, "low": 8.0, "close": 9.0, "volume": 1000},
    ])
    policy = ExecutionPolicy(
        cost=TradeCost(commission_bps=0, min_commission=0, stamp_duty_bps=0,
                       slippage_bps=0, lot_size=1, allow_fractional=True),
        books=(BookSpec("a", 0.5), BookSpec("b", 0.5)),
    )

    class ExactStop(DecisionStrategy):
        key = "exact-stop-mark"
        label = "exact stop mark"

        def books(self):
            return (BookSpec("a", 0.5), BookSpec("b", 0.5))

        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0)

        def on_start(self, ctx):
            ctx.buy(ASSET, quantity=50, book_id="a")
            ctx.buy(ASSET, quantity=50, book_id="b")
            ctx.stop(ASSET, 9.0, book_id="a")

        def on_fill(self, ctx, fill):
            if fill.reason == "stop":
                self.event = (fill.price, ctx.cash("a"), ctx.position(ASSET, "b").last_price, ctx.equity())

        def on_bar(self, ctx):
            pass

    strategy = ExactStop()
    BacktestEngine().run(
        strategy,
        EngineData(bars={ASSET: bars}, series={}, features={}, selections={}, provenance={}),
        MarketScope(assets=[AssetRef.parse(ASSET)], start_date="20260102", end_date="20260105"),
        initial_cash=1_010.0,
        execution_policy=policy,
    )

    assert strategy.event == (9.0, 455.0, 9.0, 910.0)

def test_each_new_session_resets_position_marks_to_current_open() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    second_asset = "etf:512100.SH"
    a_bars = pd.DataFrame([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260105", "open": 12.0, "high": 12.0, "low": 12.0, "close": 12.0, "volume": 1000},
    ])
    b_bars = pd.DataFrame([
        {"trade_date": "20260105", "open": 20.0, "high": 20.0, "low": 20.0, "close": 20.0, "volume": 1000},
    ])

    class NextSessionMark(DecisionStrategy):
        key = "next-session-mark"
        label = "next session mark"

        def requirements(self):
            return DataRequirements(assets=(ASSET, second_asset), warmup_bars=0)

        def on_start(self, ctx):
            ctx.target_weights({ASSET: 0.5})

        def on_bar(self, ctx):
            if ctx.trade_date == "20260102":
                ctx.buy(second_asset, quantity=1)

        def on_fill(self, ctx, fill):
            if fill.asset == second_asset:
                self.event = (ctx.position(ASSET).last_price, ctx.equity())

    strategy = NextSessionMark()
    BacktestEngine().run(
        strategy,
        EngineData(bars={ASSET: a_bars, second_asset: b_bars}, series={}, features={}, selections={}, provenance={}),
        MarketScope(assets=[AssetRef.parse(ASSET), AssetRef.parse(second_asset)], start_date="20260102", end_date="20260105"),
        initial_cash=1_000.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    assert strategy.event == (12.0, 1_100.0)



def test_indexed_feature_views_match_legacy_cutoff_and_asset_semantics() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    other_asset = "stock:600000.SH"
    other_ref = AssetRef.parse(other_asset)
    asset_ref = AssetRef.parse(ASSET)
    bars = pd.DataFrame([
        {"trade_date": date, "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000}
        for date in ("20260102", "20260105", "20260106")
    ])
    other_bars = bars.copy(deep=True)
    asset_features = pd.DataFrame([
        {"trade_date": "20260102", "asset": ASSET, "value": 10},
        {"trade_date": "20260105", "asset": other_asset, "value": 20},
        {"trade_date": "20260102", "asset": other_asset, "value": 30},
        {"trade_date": "20260105", "asset": ASSET, "value": 40},
        {"trade_date": "20260105", "asset": ASSET, "value": 41},
        {"trade_date": "20260106", "asset": ASSET, "value": 50},
    ])
    code_features = pd.DataFrame([
        {"trade_date": "20260102", "code": asset_ref.code, "value": 1},
        {"trade_date": "20260105", "code": asset_ref.code, "value": 2},
    ])
    global_features = pd.DataFrame([
        {"trade_date": "20260102", "value": 3},
        {"trade_date": "20260105", "value": 4},
    ])
    features = {"by_asset": asset_features, "by_code": code_features, "global": global_features}

    class InspectFeatures(DecisionStrategy):
        key = "inspect-indexed-features"
        label = "inspect indexed features"

        def requirements(self):
            return DataRequirements(
                assets=(ASSET, other_asset), warmup_bars=0,
                features=("by_asset", "by_code", "global"),
            )

        def on_bar(self, ctx):
            if ctx.trade_date == "20260105":
                self.by_asset = ctx.feature("by_asset", ASSET)
                self.by_code = ctx.feature("by_code", ASSET)
                self.global_with_asset = ctx.feature("global", ASSET)
                self.global_without_asset = ctx.feature("global")
                self.global_duplicates = ctx.feature("by_asset")
                self.missing_code = ctx.feature("by_code", other_asset)

                self.by_asset_before = self.by_asset.copy()
                self.by_asset["value"] = -1
                self.detached_by_asset = ctx.feature("by_asset", ASSET)
            if ctx.trade_date == "20260106":
                self.previous_asset = ctx.feature("by_asset", other_asset)

    scope = MarketScope(
        assets=[asset_ref, other_ref], start_date="20260102", end_date="20260106"
    )
    strategy = InspectFeatures()
    BacktestEngine().run(
        strategy,
        EngineData(
            bars={ASSET: bars, other_asset: other_bars}, series={}, features=features,
            selections={}, provenance={},
        ),
        scope,
        initial_cash=1_000.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    def legacy_latest(frame, cutoff, asset=None):
        result = frame.copy(deep=True)
        result["trade_date"] = result["trade_date"].map(str)
        result = result[result["trade_date"] <= cutoff]
        if asset is not None:
            key = AssetRef.parse(asset)
            column = "asset" if "asset" in result.columns else "code" if "code" in result.columns else None
            if column:
                target = key.key if column == "asset" else key.code
                result = result[result[column].astype(str) == target]
        if result.empty:
            return None
        return result.sort_values("trade_date").iloc[-1].to_dict()

    assert strategy.by_asset_before == legacy_latest(asset_features, "20260105", ASSET)
    assert strategy.by_code == legacy_latest(code_features, "20260105", ASSET)
    assert strategy.global_with_asset == legacy_latest(global_features, "20260105", ASSET)
    assert strategy.global_without_asset == legacy_latest(global_features, "20260105")
    assert strategy.global_duplicates == legacy_latest(asset_features, "20260105")
    assert strategy.missing_code is None
    assert strategy.detached_by_asset == legacy_latest(asset_features, "20260105", ASSET)
    assert strategy.previous_asset == legacy_latest(asset_features, "20260106", other_asset)
    assert asset_features.loc[4, "value"] == 41


def test_series_context_preserves_original_order_for_unsorted_prepared_index() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = pd.DataFrame([
        {"trade_date": date, "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000}
        for date in ("20260102", "20260105")
    ])
    series = pd.Series([50.0, 20.0, 10.0], index=["20260105", "20260102", "20260101"])

    class InspectSeries(DecisionStrategy):
        key = "inspect-series-order"
        label = "inspect series order"

        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0, series=("value",))

        def on_bar(self, ctx):
            if ctx.trade_date == "20260105":
                self.all_values = ctx.series("value").tolist()
                self.last_value = ctx.series("value", bars=1).tolist()
                self.dates = ctx.series("value").index.tolist()

    strategy = InspectSeries()
    BacktestEngine().run(
        strategy,
        _data(bars, EngineData, series={"value": series}),
        _scope(),
        initial_cash=1_000.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    assert strategy.all_values == [50.0, 20.0]
    assert strategy.last_value == [20.0]
    assert strategy.dates == ["20260105", "20260102"]
    assert series.index.tolist() == ["20260105", "20260102", "20260101"]


def test_same_engine_run_rebuilds_feature_and_selection_indexes() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = pd.DataFrame([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
    ])

    class ReadInputs(DecisionStrategy):
        key = "read-inputs"
        label = "read inputs"

        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0, features=("f",), selection="s")

        def on_bar(self, ctx):
            self.value = (ctx.feature("f", ASSET), ctx.selection("s"))

    def make_data(value, rank):
        return EngineData(
            bars={ASSET: bars}, series={},
            features={"f": pd.DataFrame([{"trade_date": "20260102", "asset": ASSET, "value": value}])},
            selections={"s": pd.DataFrame([{"trade_date": "20260102", "asset": ASSET, "rank": rank}])},
            provenance={},
        )

    engine = BacktestEngine()
    observed = []
    for value, rank in ((10, 1), (20, 2)):
        strategy = ReadInputs()
        engine.run(
            strategy, make_data(value, rank), _scope(), initial_cash=1_000.0,
            execution_policy=_policy(ExecutionPolicy, TradeCost),
        )
        observed.append(strategy.value)

    assert observed == [
        ({"trade_date": "20260102", "asset": ASSET, "value": 10},
         [{"trade_date": "20260102", "asset": ASSET, "rank": 1}]),
        ({"trade_date": "20260102", "asset": ASSET, "value": 20},
         [{"trade_date": "20260102", "asset": ASSET, "rank": 2}]),
    ]

def test_four_execution_timings_use_their_selected_daily_market_phase() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = pd.DataFrame([
        {"trade_date": "20260102", "open": 10.0, "high": 99.0, "low": 1.0, "close": 20.0, "volume": 1000},
        {"trade_date": "20260105", "open": 30.0, "high": 100.0, "low": 2.0, "close": 40.0, "volume": 1000},
    ])

    class TimingStrategy(DecisionStrategy):
        key = "four-timings"
        label = "four timings"

        def __init__(self):
            super().__init__()
            self.ids = {}
            self.open_reads = []
            self.close_reads = []
            self.fill_events = []

        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0)

        def on_start(self, ctx):
            self.ids["same_open"] = ctx.buy(ASSET, quantity=1, reason="same_open", timing="same_open")
            self.ids["same_close"] = ctx.buy(ASSET, quantity=1, reason="same_close", timing="same_close")

        def on_open(self, ctx):
            self.open_reads.append((ctx.trade_date, ctx.phase, ctx.as_of, ctx.price(ASSET), ctx.history(ASSET)["trade_date"].tolist()))

        def on_close(self, ctx):
            self.close_reads.append((ctx.trade_date, ctx.phase, ctx.as_of, ctx.price(ASSET), ctx.history(ASSET)["trade_date"].tolist()))
            if ctx.trade_date == "20260102":
                self.ids["next_open"] = ctx.buy(ASSET, quantity=1, reason="next_open", timing="next_open")
                self.ids["next_close"] = ctx.buy(ASSET, quantity=1, reason="next_close", timing="next_close")

        def on_fill(self, ctx, fill):
            self.fill_events.append((fill.reason, fill.trade_date, fill.event_time.phase, fill.price, ctx.as_of, ctx.history(ASSET)["trade_date"].tolist()))

    strategy = TimingStrategy()
    result = BacktestEngine().run(
        strategy,
        _data(bars, EngineData),
        _scope(),
        initial_cash=1_000.0,
        execution_policy=_policy(ExecutionPolicy, TradeCost),
    )

    assert set(strategy.ids) == {"same_open", "same_close", "next_open", "next_close"}
    assert all(isinstance(order_id, str) and order_id for order_id in strategy.ids.values())
    assert len(set(strategy.ids.values())) == 4
    assert [(event[0], event[1], event[2], event[3]) for event in strategy.fill_events] == [
        ("same_open", "20260102", "open", 10.0),
        ("same_close", "20260102", "close", 20.0),
        ("next_open", "20260105", "open", 30.0),
        ("next_close", "20260105", "close", 40.0),
    ]
    assert strategy.open_reads == [
        ("20260102", "open", None, 10.0, []),
        ("20260105", "open", "20260102", 30.0, ["20260102"]),
    ]
    assert strategy.close_reads == [
        ("20260102", "close", "20260102", 20.0, ["20260102"]),
        ("20260105", "close", "20260105", 40.0, ["20260102", "20260105"]),
    ]
    assert [point.trade_date for point in result.equity_curve] == ["20260102", "20260105"]

def test_legacy_on_bar_runs_once_at_close_and_open_only_strategy_is_supported() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = pd.DataFrame([
        {"trade_date": date, "open": 10.0, "high": 99.0, "low": 1.0, "close": 20.0, "volume": 1000}
        for date in ("20260102", "20260105")
    ])

    class Legacy(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0)
        def on_bar(self, ctx):
            self.closes.append((ctx.trade_date, ctx.phase))

    legacy = Legacy()
    legacy.closes = []
    BacktestEngine().run(legacy, _data(bars, EngineData), _scope(), execution_policy=_policy(ExecutionPolicy, TradeCost))
    assert legacy.closes == [("20260102", "close"), ("20260105", "close")]

    class OpenOnly(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0)
        def on_open(self, ctx):
            self.opens.append((ctx.trade_date, ctx.phase, ctx.price(ASSET)))

    open_only = OpenOnly()
    open_only.opens = []
    BacktestEngine().run(open_only, _data(bars, EngineData), _scope(), execution_policy=_policy(ExecutionPolicy, TradeCost))
    assert open_only.opens == [("20260102", "open", 10.0), ("20260105", "open", 10.0)]

def test_engine_rejects_intraday_frequency_and_observation_timestamps() -> None:
    from datetime import datetime
    from app.market.scope import Frequency

    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    one = pd.DataFrame([{"trade_date": "20260102", "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1000}])

    class Noop(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0)

    with pytest.raises(ValueError, match="daily frequency"):
        BacktestEngine().run(
            Noop(), _data(one, EngineData),
            MarketScope(assets=[AssetRef.parse(ASSET)], start_date="20260102", end_date="20260102", frequency=Frequency.MINUTE),
            execution_policy=_policy(ExecutionPolicy, TradeCost),
        )

    intraday = one.copy()
    intraday.loc[0, "trade_date"] = datetime(2026, 1, 2, 9, 30)
    with pytest.raises(ValueError, match="intraday timestamps"):
        BacktestEngine().run(Noop(), _data(intraday, EngineData), _scope(), execution_policy=_policy(ExecutionPolicy, TradeCost))


@pytest.mark.parametrize("bad_date", [
    "20260102153000",
    20260102153000,
    "2026-01-02 09:30:00",
    "2026-01-02T00:00:00junk",
    "20260102-extra",
])
def test_engine_rejects_compact_intraday_and_junk_daily_dates(bad_date) -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    frame = pd.DataFrame([{"trade_date": bad_date, "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1000}])

    class Noop(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0)

    with pytest.raises(ValueError, match="intraday timestamps"):
        BacktestEngine().run(Noop(), _data(frame, EngineData), _scope(), execution_policy=_policy(ExecutionPolicy, TradeCost))



@pytest.mark.parametrize("bad_timestamp", [
    pd.Timestamp("2026-01-02 00:00:00.000000001"),
    "2026-01-02T00:00:00.000000001",
    "2026-01-02x00:00:00",
])
def test_engine_rejects_submicrosecond_and_noncanonical_daily_timestamps(bad_timestamp) -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    frame = pd.DataFrame([{"trade_date": bad_timestamp, "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1000}])

    class Noop(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0)

    with pytest.raises(ValueError, match="intraday timestamps"):
        BacktestEngine().run(Noop(), _data(frame, EngineData), _scope(), execution_policy=_policy(ExecutionPolicy, TradeCost))

@pytest.mark.parametrize("valid_date", [
    "20260102",
    "2026-01-02",
    "2026/01/02",
    "2026-01-02 00:00:00",
    "2026-01-02T00:00:00",
])


def test_engine_accepts_documented_daily_date_and_midnight_forms(valid_date) -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    frame = pd.DataFrame([{"trade_date": valid_date, "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1000}])

    class Noop(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0)

    result = BacktestEngine().run(Noop(), _data(frame, EngineData), _scope(), execution_policy=_policy(ExecutionPolicy, TradeCost))
    assert [point.trade_date for point in result.equity_curve] == ["20260102"]

def test_engine_rejects_duplicate_daily_bars_instead_of_silently_replacing() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    duplicate = pd.DataFrame([
        {"trade_date": "20260102", "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1000},
        {"trade_date": "20260102", "open": 12, "high": 13, "low": 11, "close": 12, "volume": 1000},
    ])

    class Noop(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0)

    with pytest.raises(ValueError, match="duplicate daily bar key"):
        BacktestEngine().run(Noop(), _data(duplicate, EngineData), _scope(), execution_policy=_policy(ExecutionPolicy, TradeCost))
