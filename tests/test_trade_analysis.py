"""Trade analysis counts engine position lifecycles and exposes open inventory separately."""

from __future__ import annotations

from app.market.scope import AssetRef
from app.backtest.analysis import analyze_trades
from app.backtest.results_models import TradeRecord

ASSET = AssetRef(asset_type="stock", code="600000.SH")


def _buy(
    date: str,
    price: float,
    qty: float,
    fee: float,
    *,
    book_id: str = "main",
    asset: AssetRef = ASSET,
) -> TradeRecord:
    return TradeRecord(
        trade_date=date,
        asset=asset,
        side="buy",
        price=price,
        quantity=qty,
        amount=price * qty,
        fee=fee,
        reason="signal",
        book_id=book_id,
    )


def _sell(
    date: str,
    price: float,
    qty: float,
    fee: float,
    reason: str = "signal",
    *,
    book_id: str = "main",
    asset: AssetRef = ASSET,
) -> TradeRecord:
    return TradeRecord(
        trade_date=date,
        asset=asset,
        side="sell",
        price=price,
        quantity=qty,
        amount=price * qty,
        fee=fee,
        reason=reason,
        book_id=book_id,
    )


def test_round_trip_return_uses_fees() -> None:
    result = analyze_trades([_buy("20240102", 10.0, 100, 5.0), _sell("20240110", 11.0, 100, 5.5)])
    stats = result["stats"]
    assert stats["trades"] == stats["closed_round_trips"] == 1
    assert stats["fill_count"] == 2
    assert stats["wins"] == 1
    assert stats["win_rate"] == 1.0
    expected = ((1100 - 5.5) / (1000 + 5.0) - 1.0) * 100.0
    assert abs(stats["avg_return"] - round(expected, 4)) < 1e-6
    assert result["best_trade"]["return_pct"] > 0
    assert result["best_trade"] == result["worst_trade"]


def test_multiple_position_lifecycles_and_bins() -> None:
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
    assert stats["trades"] == stats["closed_round_trips"] == 3
    assert stats["fill_count"] == 6
    assert stats["wins"] == 2
    assert stats["best_return"] == 10.0
    assert stats["worst_return"] == -10.0
    assert result["best_trade"]["exit_date"] == "20240105"
    assert result["worst_trade"]["exit_date"] == "20240103"
    assert sum(bucket["count"] for bucket in result["histogram"]) == 3
    assert stats["win_rate"] == round(2 / 3, 4)


def test_partial_sells_are_one_completed_position_round_trip() -> None:
    trades = [
        _buy("20240102", 10.0, 100, 0.0),
        _sell("20240103", 12.0, 40, 0.0),
        _sell("20240104", 8.0, 60, 0.0),
    ]
    result = analyze_trades(trades)
    assert result["stats"]["trades"] == result["stats"]["closed_round_trips"] == 1
    assert result["stats"]["fill_count"] == 3
    assert result["best_trade"]["quantity"] == 100
    assert result["best_trade"]["cost"] == 1000
    assert result["best_trade"]["proceeds"] == 960
    assert result["best_trade"]["return_pct"] == -4.0


def test_adds_and_partial_sells_share_one_position_lifecycle() -> None:
    trades = [
        _buy("20240102", 10.0, 100, 1.0),
        _buy("20240103", 12.0, 100, 1.0),
        _sell("20240104", 11.0, 50, 0.5),
        _sell("20240105", 13.0, 150, 1.5),
    ]
    result = analyze_trades(trades)
    trip = result["best_trade"]
    assert result["stats"]["trades"] == result["stats"]["closed_round_trips"] == 1
    assert result["stats"]["fill_count"] == 4
    assert trip["entry_date"] == "20240102"
    assert trip["exit_date"] == "20240105"
    assert trip["quantity"] == 200
    assert trip["cost"] == 2202.0
    assert trip["proceeds"] == 2498.0
    assert trip["fee"] == 4.0


def test_open_position_is_exposed_and_excluded_from_closed_trade_stats() -> None:
    result = analyze_trades([_buy("20240102", 10.0, 100, 5.0), _sell("20240103", 11.0, 20, 1.0)])
    assert result["stats"]["trades"] == result["stats"]["closed_round_trips"] == 0
    assert result["stats"]["fill_count"] == 2
    assert result["stats"]["open_position_count"] == 1
    assert result["stats"]["win_rate"] == 0.0
    assert result["open_positions"] == [
        {
            "book_id": "main",
            "asset": "stock:600000.SH",
            "code": "600000.SH",
            "asset_type": "stock",
            "entry_date": "20240102",
            "entry_price": 10.0,
            "quantity": 80.0,
            "cost_basis": 804.0,
        }
    ]
    assert result["best_trade"] is None


def test_empty_trades() -> None:
    result = analyze_trades([])
    assert result["stats"]["trades"] == 0
    assert result["stats"]["fill_count"] == 0
    assert result["stats"]["open_position_count"] == 0
    assert result["best_trade"] is None
    assert result["worst_trade"] is None
    assert result["open_positions"] == []
    assert all(bucket["count"] == 0 for bucket in result["histogram"])


def test_same_asset_books_keep_closed_and_open_lifecycles_separate() -> None:
    result = analyze_trades([
        _buy("20240102", 10.0, 100, 1.0, book_id="a"),
        _buy("20240102", 20.0, 100, 2.0, book_id="b"),
        _sell("20240110", 12.0, 100, 1.2, book_id="a"),
    ])

    assert result["stats"]["closed_round_trips"] == 1
    assert result["stats"]["open_position_count"] == 1
    assert result["best_trade"]["book_id"] == "a"
    assert result["best_trade"]["cost"] == 1001.0
    assert result["best_trade"]["proceeds"] == 1198.8
    assert result["best_trade"]["fee"] == 2.2
    assert result["open_positions"] == [{
        "book_id": "b",
        "asset": "stock:600000.SH",
        "code": "600000.SH",
        "asset_type": "stock",
        "entry_date": "20240102",
        "entry_price": 20.0,
        "quantity": 100.0,
        "cost_basis": 2002.0,
    }]


def test_same_code_different_asset_types_keep_distinct_round_trips() -> None:
    index = AssetRef(asset_type="index", code="600000.SH")
    result = analyze_trades([
        _buy("20240102", 10.0, 100, 0.0, asset=ASSET),
        _buy("20240102", 20.0, 100, 0.0, asset=index),
        _sell("20240110", 11.0, 100, 0.0, asset=ASSET),
        _sell("20240110", 22.0, 100, 0.0, asset=index),
    ])

    assert result["stats"]["closed_round_trips"] == 2
    assert {(item["code"], item["asset_type"]) for item in result["sample"]} == {
        ("600000.SH", "stock"),
        ("600000.SH", "index"),
    }
