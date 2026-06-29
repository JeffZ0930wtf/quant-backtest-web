from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd
import pytest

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
    result = BacktestEngine().run(
        strategy,
        _scope(),
        {"stock:000001.SZ": _bars()},
    )

    assert [context.execution_date for context in strategy.seen_contexts] == [
        "20260102",
        "20260105",
    ]
    assert [context.history["trade_date"].tolist() for context in strategy.seen_contexts] == [
        ["20260101"],
        ["20260101", "20260102"],
    ]
    assert len(result.trades) == 1
    assert result.trades[0].trade_date == "20260102"
    assert result.trades[0].side == "buy"
    assert result.trades[0].price == 10.0
    assert result.trades[0].quantity == pytest.approx(0.1)
    assert result.equity_curve == [
        _approx_point("20260101", 1.0, 0.0),
        _approx_point("20260102", 1.2, 0.2),
        _approx_point("20260105", 0.8, -0.2),
    ]
    assert result.metrics.start_value == 1.0
    assert result.metrics.end_value == pytest.approx(0.8)
    assert result.metrics.total_return == pytest.approx(-0.2)
    assert result.metrics.max_drawdown == pytest.approx(1 - (0.8 / 1.2))
    assert result.payload["ignored_signals"] == [
        {
            "trade_date": "20260105",
            "asset": {"asset_type": "stock", "code": "000001.SZ"},
            "signal": "buy",
            "reason": "no_cash",
        }
    ]
    assert result.payload["warnings"] == [
        {
            "code": "insufficient_history",
            "message": "History length is below required_history_bars; signal treated as hold.",
            "start_date": "20260101",
            "end_date": "20260101",
        }
    ]


def test_engine_rejects_invalid_signal() -> None:
    strategy = RepeatingSignalStrategy("invalid", required_history_bars=0)

    with pytest.raises(ValueError, match="Invalid signal"):
        BacktestEngine().run(strategy, _scope(), {"stock:000001.SZ": _bars()})


def test_engine_requires_open_and_close_columns() -> None:
    data = pd.DataFrame(
        [
            {"trade_date": "20260101", "close": 10.0},
        ]
    )

    with pytest.raises(ValueError, match="requires open and close"):
        BacktestEngine().run(
            RepeatingSignalStrategy(Signal.HOLD, required_history_bars=0),
            _scope(),
            {"stock:000001.SZ": data},
        )


def _scope() -> MarketScope:
    return MarketScope(
        assets=[AssetRef.parse("stock:000001.SZ")],
        start_date="20260101",
        end_date="20260131",
    )


def _bars() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"trade_date": "20260101", "open": 10.0, "close": 10.0},
            {"trade_date": "20260102", "open": 10.0, "close": 12.0},
            {"trade_date": "20260105", "open": 11.0, "close": 8.0},
        ]
    )


def _approx_point(trade_date: str, value: float, return_rate: float):
    from app.strategy.base import EquityPoint

    return EquityPoint(
        trade_date=trade_date,
        value=pytest.approx(value),
        return_rate=pytest.approx(return_rate),
    )
