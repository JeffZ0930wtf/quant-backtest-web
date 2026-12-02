from __future__ import annotations

import pytest

from app.backtest.costs import DEFAULT_COST
from app.backtest.portfolio import Portfolio
from app.market.scope import AssetRef


def test_portfolio_buys_whole_lots_and_charges_fees() -> None:
    asset = AssetRef.parse("stock:000001.SZ")
    portfolio = Portfolio(initial_cash=1_000_000.0)

    trade = portfolio.buy_all(asset, trade_date="20260102", execution_price=10.0)

    fill = DEFAULT_COST.buy_fill_price(10.0)
    quantity = DEFAULT_COST.affordable_quantity(1_000_000.0, fill)
    fee = DEFAULT_COST.buy_fee(quantity * fill)

    assert trade is not None
    assert trade.side == "buy"
    assert trade.price == pytest.approx(fill)
    assert trade.quantity == pytest.approx(quantity)
    assert trade.quantity % DEFAULT_COST.lot_size == 0
    assert trade.fee == pytest.approx(fee)
    assert trade.amount == pytest.approx(quantity * fill)
    assert portfolio.cash == pytest.approx(1_000_000.0 - quantity * fill - fee)
    assert portfolio.cash >= 0
    assert portfolio.position_quantity == pytest.approx(quantity)
    # 买入后按 12 元估值：现金流 + 持仓市值
    assert portfolio.value(close_price=12.0) == pytest.approx(portfolio.cash + quantity * 12.0)


def test_portfolio_records_ignored_duplicate_buy_signal() -> None:
    asset = AssetRef.parse("stock:000001.SZ")
    portfolio = Portfolio(initial_cash=1_000_000.0)
    portfolio.buy_all(asset, trade_date="20260102", execution_price=10.0)

    trade = portfolio.buy_all(asset, trade_date="20260103", execution_price=11.0)

    assert trade is None
    assert portfolio.ignored_signals == [
        {
            "trade_date": "20260103",
            "asset": {"asset_type": "stock", "code": "000001.SZ"},
            "signal": "buy",
            "reason": "insufficient_cash_for_lot",
        }
    ]


def test_portfolio_sells_all_position_and_records_pnl() -> None:
    asset = AssetRef.parse("stock:000001.SZ")
    portfolio = Portfolio(initial_cash=1_000_000.0)
    buy = portfolio.buy_all(asset, trade_date="20260102", execution_price=10.0)
    assert buy is not None

    trade = portfolio.sell_all(asset, trade_date="20260103", execution_price=12.0)

    fill = DEFAULT_COST.sell_fill_price(12.0)
    assert trade is not None
    assert trade.side == "sell"
    assert trade.price == pytest.approx(fill)
    assert trade.quantity == pytest.approx(buy.quantity)
    assert trade.amount == pytest.approx(buy.quantity * fill)
    assert trade.pnl == pytest.approx(
        buy.quantity * fill - DEFAULT_COST.sell_fee(buy.quantity * fill) - (buy.amount + buy.fee)
    )
    assert portfolio.position_quantity == 0.0
    assert portfolio.value(close_price=9.0) == pytest.approx(portfolio.cash)
    assert len(portfolio.round_trips) == 1


def test_portfolio_records_ignored_sell_without_position() -> None:
    asset = AssetRef.parse("stock:000001.SZ")
    portfolio = Portfolio()

    trade = portfolio.sell_all(asset, trade_date="20260102", execution_price=10.0)

    assert trade is None
    assert portfolio.ignored_signals == [
        {
            "trade_date": "20260102",
            "asset": {"asset_type": "stock", "code": "000001.SZ"},
            "signal": "sell",
            "reason": "no_position",
        }
    ]
