from __future__ import annotations

import pytest

from app.backtest.portfolio import Portfolio
from app.market.scope import AssetRef


def test_portfolio_buys_all_cash_and_values_position() -> None:
    asset = AssetRef.parse("stock:000001.SZ")
    portfolio = Portfolio()

    trade = portfolio.buy_all(asset, trade_date="20260102", execution_price=10.0)

    assert trade is not None
    assert trade.trade_date == "20260102"
    assert trade.asset == asset
    assert trade.side == "buy"
    assert trade.price == 10.0
    assert trade.quantity == pytest.approx(0.1)
    assert trade.amount == 1.0
    assert portfolio.cash == 0.0
    assert portfolio.position_quantity == pytest.approx(0.1)
    assert portfolio.value(close_price=12.0) == pytest.approx(1.2)


def test_portfolio_records_ignored_duplicate_buy_signal() -> None:
    asset = AssetRef.parse("stock:000001.SZ")
    portfolio = Portfolio()
    portfolio.buy_all(asset, trade_date="20260102", execution_price=10.0)

    trade = portfolio.buy_all(asset, trade_date="20260103", execution_price=11.0)

    assert trade is None
    assert portfolio.ignored_signals == [
        {
            "trade_date": "20260103",
            "asset": {"asset_type": "stock", "code": "000001.SZ"},
            "signal": "buy",
            "reason": "no_cash",
        }
    ]


def test_portfolio_sells_all_position_and_values_cash() -> None:
    asset = AssetRef.parse("stock:000001.SZ")
    portfolio = Portfolio()
    portfolio.buy_all(asset, trade_date="20260102", execution_price=10.0)

    trade = portfolio.sell_all(asset, trade_date="20260103", execution_price=12.0)

    assert trade is not None
    assert trade.trade_date == "20260103"
    assert trade.asset == asset
    assert trade.side == "sell"
    assert trade.price == 12.0
    assert trade.quantity == pytest.approx(0.1)
    assert trade.amount == pytest.approx(1.2)
    assert portfolio.cash == pytest.approx(1.2)
    assert portfolio.position_quantity == 0.0
    assert portfolio.value(close_price=9.0) == pytest.approx(1.2)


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
