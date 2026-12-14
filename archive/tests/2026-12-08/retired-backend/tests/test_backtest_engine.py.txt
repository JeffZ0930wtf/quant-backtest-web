from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd
import pytest

from app.backtest.costs import DEFAULT_COST
from app.backtest.engine import BacktestEngine
from app.backtest.models import BacktestContext, Signal
from app.market.scope import AssetRef, MarketScope


@dataclass
class RepeatingSignalStrategy:
    signal: Any
    name: str = "repeating-signal"
    required_history_bars: int = 1
    seen_contexts: list[BacktestContext] = field(default_factory=list)

    def generate_signal(self, context: BacktestContext):
        self.seen_contexts.append(context)
        return self.signal


def test_engine_executes_at_open_values_at_close_and_records_diagnostics() -> None:
    strategy = RepeatingSignalStrategy(Signal.BUY)
    result = BacktestEngine().run(strategy, _scope(), {"stock:000001.SZ": _bars()})

    # 时序契约：t 日只能看到 t 之前的数据，用 t 日开盘价成交。
    assert [context.execution_date for context in strategy.seen_contexts] == [
        "20260102",
        "20260105",
    ]
    assert [context.history["trade_date"].tolist() for context in strategy.seen_contexts] == [
        ["20260101"],
        ["20260101", "20260102"],
    ]

    # 整手 + 成本：100 万股本金、10.0 开盘、2bp 滑点 + 2.5bp 佣金（最低 5 元）。
    fill = DEFAULT_COST.buy_fill_price(10.0)
    quantity = DEFAULT_COST.affordable_quantity(1_000_000.0, fill)
    fee = DEFAULT_COST.buy_fee(quantity * fill)
    cash_left = 1_000_000.0 - quantity * fill - fee

    assert quantity == pytest.approx(99_900.0)
    assert quantity % DEFAULT_COST.lot_size == 0
    assert len(result.trades) == 1
    buy = result.trades[0]
    assert buy.trade_date == "20260102"
    assert buy.side == "buy"
    assert buy.price == pytest.approx(fill)
    assert buy.fee == pytest.approx(fee)
    assert buy.reason == "signal"

    assert [p.value for p in result.equity_curve] == pytest.approx(
        [
            1_000_000.0,
            cash_left + quantity * 12.0,
            cash_left + quantity * 8.0,
        ]
    )
    assert result.metrics.initial_value == pytest.approx(1_000_000.0)
    assert result.metrics.max_drawdown < 0  # 负数口径
    assert result.equity_curve[-1].drawdown == pytest.approx(result.metrics.max_drawdown)

    # 第二个 BUY 在已持仓时被忽略
    assert result.payload["ignored_signals"][0]["reason"] == "already_in_position"
    assert result.payload["warnings"][0]["code"] == "insufficient_history"
    assert result.payload["cost"]["lot_size"] == 100


def test_engine_skips_days_without_volume() -> None:
    bars = _bars()
    bars.loc[1, "volume"] = 0  # 20260102 停牌
    result = BacktestEngine().run(
        RepeatingSignalStrategy(Signal.BUY), _scope(), {"stock:000001.SZ": bars}
    )
    # 停牌日不成交，顺延到下一个可交易日
    assert [t.trade_date for t in result.trades] == ["20260105"]
    assert result.equity_curve[1].value == pytest.approx(1_000_000.0)


def test_engine_records_round_trip_pnl_and_turnover() -> None:
    strategy = _BuyThenSell()
    result = BacktestEngine().run(strategy, _scope(), {"stock:000001.SZ": _bars()})
    sells = [t for t in result.trades if t.side == "sell"]
    assert len(sells) == 1
    assert sells[0].pnl is not None and sells[0].pnl < 0  # 12 买、8 卖
    assert result.metrics.trade_count == 1
    assert result.metrics.win_rate == pytest.approx(0.0)
    assert result.metrics.turnover > 0


def test_engine_rejects_invalid_signal() -> None:
    strategy = RepeatingSignalStrategy("invalid", required_history_bars=0)

    with pytest.raises(ValueError, match="Invalid signal"):
        BacktestEngine().run(strategy, _scope(), {"stock:000001.SZ": _bars()})


def test_engine_requires_open_and_close_columns() -> None:
    data = pd.DataFrame([{"trade_date": "20260101", "close": 10.0}])

    with pytest.raises(ValueError, match="requires open and close"):
        BacktestEngine().run(
            RepeatingSignalStrategy(Signal.HOLD, required_history_bars=0),
            _scope(),
            {"stock:000001.SZ": data},
        )


@dataclass
class _BuyThenSell:
    name: str = "buy-then-sell"
    required_history_bars: int = 0
    calls: int = 0

    def generate_signal(self, context: BacktestContext):
        self.calls += 1
        return Signal.BUY if self.calls == 1 else Signal.SELL


def _scope() -> MarketScope:
    return MarketScope(
        assets=[AssetRef.parse("stock:000001.SZ")],
        start_date="20260101",
        end_date="20260131",
    )


def _bars() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"trade_date": "20260101", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
            {"trade_date": "20260102", "open": 10.0, "high": 12.0, "low": 9.9, "close": 12.0, "volume": 1000},
            {"trade_date": "20260105", "open": 11.0, "high": 11.2, "low": 8.0, "close": 8.0, "volume": 1000},
        ]
    )
