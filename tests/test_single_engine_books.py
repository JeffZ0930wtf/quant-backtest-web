from __future__ import annotations

import inspect

import pandas as pd
import pytest

from app.backtest.engine import BacktestEngine
from app.market.scope import AssetRef, MarketScope

ASSET = "etf:510300.SH"


def _api():
    assert list(inspect.signature(BacktestEngine.run).parameters) == [
        "self", "strategy", "data", "scope", "initial_cash", "execution_policy", "progress"
    ]
    from app.backtest.costs import TradeCost
    from app.backtest.data import DataRequirements, EngineData
    from app.backtest.orders import BookSpec, ExecutionPolicy
    from app.backtest.strategy import DecisionStrategy
    return DataRequirements, EngineData, BookSpec, ExecutionPolicy, TradeCost, DecisionStrategy


def test_books_hold_same_asset_independently_and_conserve_account_equity() -> None:
    DataRequirements, EngineData, BookSpec, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = pd.DataFrame([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260105", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
    ])
    data = EngineData(bars={ASSET: bars}, series={}, features={}, selections={}, provenance={})
    scope = MarketScope(assets=[AssetRef.parse(ASSET)], start_date="20260102", end_date="20260105")
    policy = ExecutionPolicy(
        cost=TradeCost(commission_bps=0, min_commission=0, stamp_duty_bps=0, slippage_bps=0,
                       lot_size=1, allow_fractional=True),
        books=(BookSpec("a", 0.4), BookSpec("b", 0.6)),
    )

    class TwoBooks(DecisionStrategy):
        key = "two-books"
        label = "two books"

        def books(self):
            return (BookSpec("a", 0.4), BookSpec("b", 0.6))

        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0)

        def __init__(self):
            super().__init__()
            self.fill_books = []

        def on_start(self, ctx):
            ctx.target_weights({ASSET: 1.0}, book_id="a")
            ctx.target_weights({ASSET: 1.0}, book_id="b")

        def on_fill(self, ctx, fill):
            self.fill_books.append(fill.book_id)

        def on_bar(self, ctx):
            if ctx.trade_date == "20260102":
                self.start_positions = {
                    book: ctx.position(ASSET, book_id=book).quantity
                    for book in ("a", "b")
                }
                ctx.sell(ASSET, fraction=0.5, book_id="a")

    strategy = TwoBooks()
    result = BacktestEngine().run(strategy, data, scope, initial_cash=1_000.0, execution_policy=policy)

    assert strategy.fill_books == ["a", "b", "a"]
    assert strategy.start_positions == {"a": 40.0, "b": 60.0}
    snapshot = result.payload["account_snapshots"][-1]
    assert snapshot["books"]["a"]["equity"] == pytest.approx(400.0)
    assert snapshot["books"]["b"]["equity"] == pytest.approx(600.0)
    assert snapshot["cash"] == pytest.approx(
        snapshot["unassigned_cash"] + sum(book["cash"] for book in snapshot["books"].values())
    )
    assert snapshot["equity"] == pytest.approx(
        snapshot["unassigned_cash"] + sum(book["equity"] for book in snapshot["books"].values())
    )
    assert {item["book_id"]: item["quantity"] for item in result.payload["open_positions"]} == {
        "a": 20.0,
        "b": 60.0,
    }


def test_policy_rejects_book_weights_that_exceed_initial_capital() -> None:
    _, _, BookSpec, ExecutionPolicy, TradeCost, _ = _api()
    cost = TradeCost(slippage_bps=0)

    with pytest.raises(ValueError, match="sum to at most 1"):
        ExecutionPolicy(cost=cost, books=(BookSpec("a", 0.7), BookSpec("b", 0.4)))


def test_trade_records_keep_book_identity_for_same_asset_round_trips() -> None:
    DataRequirements, EngineData, BookSpec, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = pd.DataFrame([
        {"trade_date": date, "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000}
        for date in ("20260102", "20260105", "20260106")
    ])
    data = EngineData(bars={ASSET: bars}, series={}, features={}, selections={}, provenance={})
    scope = MarketScope(assets=[AssetRef.parse(ASSET)], start_date="20260102", end_date="20260106")
    policy = ExecutionPolicy(
        cost=TradeCost(commission_bps=0, min_commission=0, stamp_duty_bps=0, slippage_bps=0,
                       lot_size=1, allow_fractional=True),
        books=(BookSpec("a", 0.5), BookSpec("b", 0.5)),
    )

    class CloseIndependently(DecisionStrategy):
        key = "close-independent-books"
        label = "close independent books"

        def books(self):
            return (BookSpec("a", 0.5), BookSpec("b", 0.5))

        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0)

        def on_start(self, ctx):
            ctx.target_weights({ASSET: 1.0}, book_id="a")
            ctx.target_weights({ASSET: 1.0}, book_id="b")

        def on_bar(self, ctx):
            if ctx.trade_date == "20260102":
                ctx.target_weights({}, book_id="a")
            elif ctx.trade_date == "20260105":
                self.after_a_closed = {
                    position.book_id: position.quantity for position in ctx.positions()
                }
                ctx.target_weights({}, book_id="b")

    strategy = CloseIndependently()
    result = BacktestEngine().run(
        strategy, data, scope, initial_cash=2_000.0, execution_policy=policy
    )
    from app.backtest.results_models import TradeRecord
    legacy_record = TradeRecord("20260102", AssetRef.parse(ASSET), "buy", 10.0, 1.0, 10.0)

    assert legacy_record.book_id == "main"
    assert result.metrics.trade_count == 2
    assert [trade.book_id for trade in result.trades] == ["a", "b", "a", "b"]
    assert [trade.side for trade in result.trades] == ["buy", "buy", "sell", "sell"]
    assert result.payload["open_positions"] == []
    assert strategy.after_a_closed == {"b": 100.0}
    serialized_trades = result.to_dict()["trades"]
    assert [trade["book_id"] for trade in serialized_trades] == ["a", "b", "a", "b"]
