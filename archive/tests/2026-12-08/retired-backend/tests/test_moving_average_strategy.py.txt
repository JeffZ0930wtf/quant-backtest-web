from __future__ import annotations

import pandas as pd
import pytest

from app.backtest.costs import DEFAULT_COST
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.market.history import MarketHistoryService
from app.market.scope import AssetRef, MarketScope
from app.strategy.registry import get_strategy
from app.strategy.runner import run_strategy

INITIAL = 1_000_000.0


def test_ma5_cross_strategy_buys_on_cross_above_and_sells_on_cross_below(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(
        pd.DataFrame(
            [
                {"ts_code": "000001.SZ", "trade_date": "20260101", "open": 10.0, "close": 10.0},
                {"ts_code": "000001.SZ", "trade_date": "20260102", "open": 10.0, "close": 10.0},
                {"ts_code": "000001.SZ", "trade_date": "20260105", "open": 10.0, "close": 10.0},
                {"ts_code": "000001.SZ", "trade_date": "20260106", "open": 10.0, "close": 10.0},
                {"ts_code": "000001.SZ", "trade_date": "20260107", "open": 9.0, "close": 9.0},
                {"ts_code": "000001.SZ", "trade_date": "20260108", "open": 11.0, "close": 11.0},
                {"ts_code": "000001.SZ", "trade_date": "20260109", "open": 11.0, "close": 8.0},
                {"ts_code": "000001.SZ", "trade_date": "20260112", "open": 8.0, "close": 8.0},
            ]
        ),
        asset_type="stock",
        code="000001.SZ",
    )
    scope = MarketScope(
        assets=[AssetRef.parse("stock:000001.SZ")],
        start_date="20260101",
        end_date="20260131",
    )

    result = run_strategy(
        get_strategy("ma5-cross"),
        scope,
        MarketHistoryService(DuckDBMarketData(store)),
    )

    fill_buy = DEFAULT_COST.buy_fill_price(11.0)
    quantity = DEFAULT_COST.affordable_quantity(INITIAL, fill_buy)
    buy_fee = DEFAULT_COST.buy_fee(quantity * fill_buy)
    cash_after_buy = INITIAL - quantity * fill_buy - buy_fee

    fill_sell = DEFAULT_COST.sell_fill_price(8.0)
    sell_amount = quantity * fill_sell
    proceeds = sell_amount - DEFAULT_COST.sell_fee(sell_amount)

    assert result.strategy_name == "ma5-cross"
    assert result.payload["asset_count"] == 1
    assert result.payload["ma_window"] == 5
    assert result.payload["ignored_signals"] == []
    assert result.payload["cost"]["lot_size"] == 100
    assert result.payload["warnings"] == [
        {
            "code": "insufficient_history",
            "message": "History length is below required_history_bars; signal treated as hold.",
            "start_date": "20260101",
            "end_date": "20260108",
        }
    ]

    assert [trade.side for trade in result.trades] == ["buy", "sell"]
    buy, sell = result.trades
    assert buy.trade_date == "20260109"
    assert buy.price == pytest.approx(fill_buy)
    assert buy.quantity == pytest.approx(quantity)
    assert buy.quantity % DEFAULT_COST.lot_size == 0
    assert buy.fee == pytest.approx(buy_fee)
    assert sell.trade_date == "20260112"
    assert sell.price == pytest.approx(fill_sell)
    assert sell.quantity == pytest.approx(quantity)
    assert sell.pnl == pytest.approx(proceeds - (quantity * fill_buy + buy_fee))

    assert [point.trade_date for point in result.equity_curve] == [
        "20260101",
        "20260102",
        "20260105",
        "20260106",
        "20260107",
        "20260108",
        "20260109",
        "20260112",
    ]
    # 20260109 收盘 8 元仍持仓，20260112 开盘卖出后变成「现金 + 卖出净额」
    assert result.equity_curve[6].value == pytest.approx(cash_after_buy + quantity * 8.0)
    final_value = cash_after_buy + proceeds
    assert result.equity_curve[-1].value == pytest.approx(final_value)

    assert result.metrics.initial_value == pytest.approx(INITIAL)
    assert result.metrics.final_value == pytest.approx(final_value)
    assert result.metrics.total_return == pytest.approx(final_value / INITIAL - 1)
    assert result.metrics.max_drawdown < 0
    assert result.metrics.trade_count == 1
    assert result.metrics.win_rate == pytest.approx(0.0)  # 11.0 买、8.0 卖
