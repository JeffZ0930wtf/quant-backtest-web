from __future__ import annotations

import pandas as pd

from app.factors.models import FactorRequest
from app.market.scope import AssetRef, AssetType, MarketScope
from app.portfolio_backtest.engine import PortfolioBacktestEngine
from app.portfolio_backtest.models import PortfolioBacktestRequest, PositionLimit
from app.screener.models import ScreenerFilter, ScreenerSort, ScreenerUniverse


def test_portfolio_backtest_engine_rebalances_ranked_candidates() -> None:
    request = PortfolioBacktestRequest(
        scope=MarketScope(
            assets=[_asset("000001.SZ"), _asset("600000.SH")],
            start_date="20260102",
            end_date="20260103",
        ),
        universe=ScreenerUniverse(type="manual", codes=["000001", "600000"]),
        factor_requests=[FactorRequest(id="return_pct", kind="window", params={"window": 1}, alias="ret1")],
        screening_rules=[ScreenerFilter(field="close", operator=">", value=0)],
        ranking_rules=[ScreenerSort(field="amount", direction="desc")],
        position_limits=PositionLimit(max_positions=1, max_weight_per_asset=0.5, cash_reserve=0.1),
    )

    result = PortfolioBacktestEngine().run(request, _market_data())

    assert result.strategy_name == "portfolio-screener"
    assert [point.trade_date for point in result.equity_curve] == ["20260102", "20260103"]
    assert [trade.asset.code for trade in result.trades] == ["600000.SH", "000001.SZ", "600000.SH"]
    assert [trade.side for trade in result.trades] == ["buy", "buy", "sell"]
    assert result.positions[0].positions[0].asset.code == "600000.SH"
    assert result.positions[0].positions[0].weight == 0.5
    assert result.positions[1].positions[0].asset.code == "000001.SZ"
    assert result.positions[1].positions[0].weight == 0.5
    assert result.daily_selections[0].selection_date == "20260101"
    assert result.daily_selections[0].execution_date == "20260102"
    assert result.daily_selections[0].candidates[0]["asset"]["code"] == "600000.SH"
    assert result.daily_selections[1].selection_date == "20260102"
    assert result.daily_selections[1].execution_date == "20260103"
    assert result.daily_selections[1].candidates[0]["asset"]["code"] == "000001.SZ"
    assert result.metrics.start_value == 1.0
    assert result.metrics.end_value == 1.05
    assert result.metrics.total_return == 0.05
    assert result.warnings == []


def test_portfolio_backtest_engine_warns_and_skips_missing_assets() -> None:
    request = PortfolioBacktestRequest(
        scope=MarketScope(
            assets=[_asset("000001.SZ"), _asset("002074.SZ")],
            start_date="20260102",
            end_date="20260102",
        ),
        universe=ScreenerUniverse(type="manual", codes=["000001", "002074"]),
        screening_rules=[ScreenerFilter(field="close", operator=">", value=0)],
        position_limits=PositionLimit(max_positions=2, max_weight_per_asset=0.5),
    )

    result = PortfolioBacktestEngine().run(request, {"stock:000001.SZ": _bars("000001.SZ")})

    assert result.positions[0].positions[0].asset.code == "000001.SZ"
    assert result.warnings == ["No market data for asset: stock:002074.SZ"]


def _market_data() -> dict[str, pd.DataFrame]:
    return {
        "stock:000001.SZ": _bars(
            "000001.SZ",
            [
                ("20260101", 10.0, 10.0, 100.0),
                ("20260102", 10.0, 10.0, 300.0),
                ("20260103", 10.0, 10.0, 300.0),
            ],
        ),
        "stock:600000.SH": _bars(
            "600000.SH",
            [
                ("20260101", 20.0, 20.0, 200.0),
                ("20260102", 20.0, 20.0, 100.0),
                ("20260103", 22.0, 22.0, 100.0),
            ],
        ),
    }


def _bars(
    code: str,
    rows: list[tuple[str, float, float, float]] | None = None,
) -> pd.DataFrame:
    selected = rows or [
        ("20260101", 10.0, 10.0, 100.0),
        ("20260102", 10.0, 10.0, 100.0),
    ]
    return pd.DataFrame(
        [
            {
                "ts_code": code,
                "trade_date": trade_date,
                "open": open_price,
                "high": max(open_price, close_price),
                "low": min(open_price, close_price),
                "close": close_price,
                "vol": amount * 10,
                "amount": amount,
            }
            for trade_date, open_price, close_price, amount in selected
        ]
    )


def _asset(code: str) -> AssetRef:
    return AssetRef(asset_type=AssetType.STOCK, code=code)
