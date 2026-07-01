from __future__ import annotations

from app.market.scope import AssetRef, AssetType
from app.portfolio_backtest.account import PortfolioAccount


def test_portfolio_account_rebalances_to_target_weights() -> None:
    account = PortfolioAccount(initial_cash=1.0)
    assets = {
        "stock:000001.SZ": _asset("000001.SZ"),
        "stock:600000.SH": _asset("600000.SH"),
    }

    trades = account.rebalance(
        target_weights={"stock:000001.SZ": 0.4, "stock:600000.SH": 0.3},
        execution_prices={"stock:000001.SZ": 10.0, "stock:600000.SH": 20.0},
        assets=assets,
        trade_date="20260102",
    )
    snapshot = account.snapshot(
        close_prices={"stock:000001.SZ": 10.0, "stock:600000.SH": 20.0},
        assets=assets,
        trade_date="20260102",
    )

    assert account.cash == 0.3
    assert [(trade.asset.code, trade.side, trade.amount) for trade in trades] == [
        ("000001.SZ", "buy", 0.4),
        ("600000.SH", "buy", 0.3),
    ]
    assert snapshot.total_value == 1.0
    assert [(item.asset.code, item.weight) for item in snapshot.positions] == [
        ("000001.SZ", 0.4),
        ("600000.SH", 0.3),
    ]


def test_portfolio_account_sells_removed_target_position() -> None:
    account = PortfolioAccount(initial_cash=1.0)
    assets = {"stock:000001.SZ": _asset("000001.SZ")}
    account.rebalance(
        target_weights={"stock:000001.SZ": 0.5},
        execution_prices={"stock:000001.SZ": 10.0},
        assets=assets,
        trade_date="20260102",
    )

    trades = account.rebalance(
        target_weights={},
        execution_prices={"stock:000001.SZ": 12.0},
        assets=assets,
        trade_date="20260103",
    )
    snapshot = account.snapshot(
        close_prices={"stock:000001.SZ": 12.0},
        assets=assets,
        trade_date="20260103",
    )

    assert [(trade.side, trade.price, trade.amount) for trade in trades] == [("sell", 12.0, 0.6)]
    assert account.cash == 1.1
    assert snapshot.total_value == 1.1
    assert snapshot.positions == []


def _asset(code: str) -> AssetRef:
    return AssetRef(asset_type=AssetType.STOCK, code=code)
