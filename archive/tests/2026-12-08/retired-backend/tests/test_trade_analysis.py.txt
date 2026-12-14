"""成交分析（分布 + 最好/最差交割单）的单元测试。"""

from __future__ import annotations

from app.market.scope import AssetRef
from app.backtest.analysis import analyze_trades
from app.strategy.base import TradeRecord

ASSET = AssetRef(asset_type="stock", code="600000.SH")


def _buy(date: str, price: float, qty: float, fee: float) -> TradeRecord:
    return TradeRecord(
        trade_date=date,
        asset=ASSET,
        side="buy",
        price=price,
        quantity=qty,
        amount=price * qty,
        fee=fee,
        reason="signal",
    )


def _sell(date: str, price: float, qty: float, fee: float, reason: str = "signal") -> TradeRecord:
    return TradeRecord(
        trade_date=date,
        asset=ASSET,
        side="sell",
        price=price,
        quantity=qty,
        amount=price * qty,
        fee=fee,
        reason=reason,
    )


def test_round_trip_return_uses_fees() -> None:
    trades = [_buy("20240102", 10.0, 100, 5.0), _sell("20240110", 11.0, 100, 5.5)]
    result = analyze_trades(trades)
    stats = result["stats"]
    assert stats["trades"] == 1
    assert stats["wins"] == 1
    assert stats["win_rate"] == 1.0
    expected = ((1100 - 5.5) / (1000 + 5.0) - 1.0) * 100.0
    assert abs(stats["avg_return"] - round(expected, 4)) < 1e-6
    assert result["best_trade"]["return_pct"] > 0
    assert result["best_trade"] == result["worst_trade"]


def test_multiple_trades_stats_and_bins() -> None:
    trades = [
        _buy("20240102", 10.0, 100, 0.0),
        _sell("20240103", 9.0, 100, 0.0),  # -10%
        _buy("20240104", 10.0, 100, 0.0),
        _sell("20240105", 11.0, 100, 0.0),  # +10%
        _buy("20240106", 10.0, 100, 0.0),
        _sell("20240107", 10.05, 100, 0.0),  # +0.5%
    ]
    result = analyze_trades(trades)
    stats = result["stats"]
    assert stats["trades"] == 3
    assert stats["wins"] == 2
    assert stats["best_return"] == 10.0
    assert stats["worst_return"] == -10.0
    assert result["best_trade"]["exit_date"] == "20240105"
    assert result["worst_trade"]["exit_date"] == "20240103"
    total = sum(bucket["count"] for bucket in result["histogram"])
    assert total == 3
    assert result["stats"]["win_rate"] == round(2 / 3, 4)


def test_partial_sell_pairs_fifo() -> None:
    trades = [
        _buy("20240102", 10.0, 100, 0.0),
        _sell("20240103", 12.0, 40, 0.0),
        _sell("20240104", 8.0, 60, 0.0),
    ]
    result = analyze_trades(trades)
    assert result["stats"]["trades"] == 2
    assert result["best_trade"]["return_pct"] == 20.0
    assert result["worst_trade"]["return_pct"] == -20.0


def test_empty_trades() -> None:
    result = analyze_trades([])
    assert result["stats"]["trades"] == 0
    assert result["best_trade"] is None
    assert result["worst_trade"] is None
    assert all(bucket["count"] == 0 for bucket in result["histogram"])
