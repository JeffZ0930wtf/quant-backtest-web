from __future__ import annotations

import pandas as pd

from app.factors.models import FactorRequest
from app.indicators.models import IndicatorRequest
from app.screener.engine import ScreenerEngine
from app.screener.models import ScreenerFilter, ScreenerRequest, ScreenerSort, ScreenerUniverse


def test_screener_engine_filters_with_indicator_field_ref() -> None:
    request = ScreenerRequest(
        trade_date="20260103",
        universe=ScreenerUniverse(type="manual", codes=["000001", "600000"]),
        indicators=[IndicatorRequest(id="ma", params={"windows": [2, 3]})],
        filters=[
            ScreenerFilter(field="ma2", operator=">", field_ref="ma3"),
            ScreenerFilter(field="amount", operator=">=", value=300000.0),
        ],
        sort=[ScreenerSort(field="amount", direction="desc")],
        limit=10,
    )

    result = ScreenerEngine().run(request, _market_data())

    assert result.trade_date == "20260103"
    assert result.universe_count == 2
    assert result.candidate_count == 1
    assert result.results[0].rank == 1
    assert result.results[0].asset.code == "000001.SZ"
    assert result.results[0].fields["ma2"] == 13.0
    assert result.results[0].fields["ma3"] == 12.0
    assert result.warnings == []


def test_screener_engine_applies_sort_and_limit() -> None:
    request = ScreenerRequest(
        trade_date="20260103",
        universe=ScreenerUniverse(type="manual", codes=["000001", "600000"]),
        filters=[ScreenerFilter(field="close", operator=">", value=0)],
        sort=[ScreenerSort(field="amount", direction="desc")],
        limit=1,
    )

    result = ScreenerEngine().run(request, _market_data())

    assert result.candidate_count == 1
    assert result.results[0].asset.code == "600000.SH"
    assert result.results[0].fields["amount"] == 500000.0


def test_screener_engine_filters_with_factor_request() -> None:
    request = ScreenerRequest(
        trade_date="20260103",
        universe=ScreenerUniverse(type="manual", codes=["000001", "600000"]),
        factors=[FactorRequest(id="return_pct", kind="window", params={"window": 2}, alias="ret2")],
        filters=[ScreenerFilter(field="ret2", operator=">", value=0.2)],
        sort=[ScreenerSort(field="ret2", direction="desc")],
        limit=10,
    )

    result = ScreenerEngine().run(request, _market_data())

    assert result.candidate_count == 1
    assert result.results[0].asset.code == "000001.SZ"
    assert result.results[0].fields["ret2"] == 0.4


def test_screener_engine_filters_with_daily_basic_factor() -> None:
    request = ScreenerRequest(
        trade_date="20260103",
        universe=ScreenerUniverse(type="manual", codes=["000001", "600000"]),
        factors=[FactorRequest(id="total_mv", kind="static")],
        filters=[ScreenerFilter(field="total_mv", operator="<", value=20000.0)],
        sort=[ScreenerSort(field="total_mv", direction="asc")],
        limit=10,
    )

    result = ScreenerEngine().run(
        request,
        _market_data(),
        daily_basic_data={
            "stock:000001.SZ": {"total_mv": 15000.0},
            "stock:600000.SH": {"total_mv": 25000.0},
        },
    )

    assert result.candidate_count == 1
    assert result.results[0].asset.code == "000001.SZ"
    assert result.results[0].fields["total_mv"] == 15000.0
    assert result.warnings == []


def test_screener_engine_warns_and_skips_missing_market_data() -> None:
    request = ScreenerRequest(
        trade_date="20260103",
        universe=ScreenerUniverse(type="manual", codes=["000001", "002074"]),
        filters=[ScreenerFilter(field="close", operator=">", value=0)],
    )

    result = ScreenerEngine().run(request, _market_data())

    assert result.universe_count == 2
    assert result.candidate_count == 1
    assert result.results[0].asset.code == "000001.SZ"
    assert result.warnings == ["No market data for asset: stock:002074.SZ"]


def _market_data() -> dict[str, pd.DataFrame]:
    return {
        "stock:000001.SZ": pd.DataFrame(
            [
                _bar("20260101", close=10.0, amount=100.0),
                _bar("20260102", close=12.0, amount=200.0),
                _bar("20260103", close=14.0, amount=300.0),
            ]
        ),
        "stock:600000.SH": pd.DataFrame(
            [
                _bar("20260101", close=10.0, amount=300.0),
                _bar("20260102", close=9.0, amount=400.0),
                _bar("20260103", close=8.0, amount=500.0),
            ]
        ),
    }


def _bar(trade_date: str, *, close: float, amount: float) -> dict[str, float | str]:
    return {
        "trade_date": trade_date,
        "open": close,
        "high": close + 0.5,
        "low": close - 0.5,
        "close": close,
        "vol": amount * 10,
        "amount": amount,
    }
