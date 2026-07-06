from __future__ import annotations

from app.market.scope import AssetRef, AssetType
from app.portfolio_backtest.models import PortfolioTrade, PositionSnapshot, PositionSnapshotItem
from app.portfolio_strategies.attribution import calculate_asset_contributions
from app.portfolio_strategies.registry import get_portfolio_strategy, list_portfolio_strategies


def test_registry_lists_example_portfolio_strategy() -> None:
    strategies = list_portfolio_strategies()

    assert [item.name for item in strategies] == ["ma-volume-breakout"]
    assert strategies[0].status == "example"
    assert strategies[0].frequency == "daily"
    assert strategies[0].adjust == "none"


def test_example_strategy_definition_contains_execution_policy() -> None:
    definition = get_portfolio_strategy("ma-volume-breakout").build()

    assert definition.name == "ma-volume-breakout"
    assert definition.status == "example"
    assert definition.universe.codes == ["000001.SZ", "600000.SH", "601799.SH"]
    assert definition.position_limits.max_positions == 5
    assert definition.position_limits.max_weight_per_asset == 0.2
    assert definition.rebalance_frequency == "daily"
    assert definition.sell_policy == "sell_if_not_selected"
    assert definition.cash_policy == "fully_invest_available_cash"
    assert definition.warmup_days == 60
    assert [item.model_dump(mode="json") for item in definition.factor_requests] == [
        {"id": "ma", "kind": "indicator", "params": {"windows": [2]}, "alias": None}
    ]
    assert definition.to_snapshot()["factor_requests"] == [
        {"id": "ma", "kind": "indicator", "params": {"windows": [2]}, "alias": None}
    ]


def test_unknown_portfolio_strategy_has_clear_error() -> None:
    try:
        get_portfolio_strategy("missing")
    except ValueError as exc:
        assert str(exc) == "Unknown portfolio strategy: missing"
    else:  # pragma: no cover - assertion clarity
        raise AssertionError("expected ValueError")


def test_asset_contributions_include_multiple_round_trips_and_open_position() -> None:
    asset_a = _asset("000001.SZ")
    asset_b = _asset("600000.SH")
    trades = [
        _trade("20260102", asset_a, "buy", 0.40),
        _trade("20260103", asset_a, "sell", 0.44),
        _trade("20260104", asset_a, "buy", 0.20),
        _trade("20260105", asset_a, "sell", 0.18),
        _trade("20260102", asset_b, "buy", 0.30),
    ]
    positions = [
        PositionSnapshot(
            trade_date="20260105",
            cash=0.72,
            total_value=1.07,
            positions=[
                PositionSnapshotItem(
                    asset=asset_b,
                    quantity=0.01,
                    close_price=35.0,
                    market_value=0.35,
                    weight=0.3271028037,
                )
            ],
        )
    ]

    result = calculate_asset_contributions(trades, positions)

    assert result.warnings == []
    assert result.best_asset == {
        "asset": {"asset_type": "stock", "code": "600000.SH"},
        "buy_amount": 0.3,
        "sell_amount": 0.0,
        "ending_market_value": 0.35,
        "pnl": 0.05,
        "return_rate": 0.1666666667,
        "first_trade_date": "20260102",
        "last_trade_date": "20260102",
    }
    assert result.worst_asset == {
        "asset": {"asset_type": "stock", "code": "000001.SZ"},
        "buy_amount": 0.6,
        "sell_amount": 0.62,
        "ending_market_value": 0.0,
        "pnl": 0.02,
        "return_rate": 0.0333333333,
        "first_trade_date": "20260102",
        "last_trade_date": "20260105",
    }
    assert [item["asset"]["code"] for item in result.asset_contributions] == ["600000.SH", "000001.SZ"]


def test_asset_contributions_warn_when_final_position_value_is_missing() -> None:
    asset = _asset("000001.SZ")
    trades = [_trade("20260102", asset, "buy", 0.4)]

    result = calculate_asset_contributions(trades, [])

    assert result.asset_contributions[0]["ending_market_value"] == 0.0
    assert result.asset_contributions[0]["pnl"] == -0.4
    assert result.warnings == ["Ending market value is missing for open position: stock:000001.SZ"]


def test_asset_contributions_are_empty_without_trades() -> None:
    result = calculate_asset_contributions([], [])

    assert result.asset_contributions == []
    assert result.best_asset is None
    assert result.worst_asset is None
    assert result.warnings == []


def _asset(code: str) -> AssetRef:
    return AssetRef(asset_type=AssetType.STOCK, code=code)


def _trade(trade_date: str, asset: AssetRef, side: str, amount: float) -> PortfolioTrade:
    return PortfolioTrade(
        trade_date=trade_date,
        asset=asset,
        side=side,  # type: ignore[arg-type]
        price=10.0,
        quantity=amount / 10.0,
        amount=amount,
    )
