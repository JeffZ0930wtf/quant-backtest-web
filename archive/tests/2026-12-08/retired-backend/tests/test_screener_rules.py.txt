from __future__ import annotations

import pytest

from app.screener.models import ScreenerFilter, ScreenerSort
from app.screener.rules import apply_sort, evaluate_filters


def test_evaluate_filters_supports_value_comparisons() -> None:
    row = {"close": 12.5, "amount": 150000000.0}
    filters = [
        ScreenerFilter(field="close", operator=">", value=10),
        ScreenerFilter(field="amount", operator=">=", value=100000000),
        ScreenerFilter(field="close", operator="!=", value=11),
    ]

    assert evaluate_filters(row, filters) is True


def test_evaluate_filters_supports_field_ref_comparison() -> None:
    row = {"ma5": 12.5, "ma20": 11.8}
    filters = [ScreenerFilter(field="ma5", operator=">", field_ref="ma20")]

    assert evaluate_filters(row, filters) is True


def test_evaluate_filters_returns_false_when_any_condition_fails() -> None:
    row = {"close": 8.0, "amount": 150000000.0}
    filters = [
        ScreenerFilter(field="close", operator=">", value=10),
        ScreenerFilter(field="amount", operator=">=", value=100000000),
    ]

    assert evaluate_filters(row, filters) is False


def test_evaluate_filters_raises_for_missing_field() -> None:
    with pytest.raises(ValueError, match="Screener field not found: ma5"):
        evaluate_filters({"close": 10.0}, [ScreenerFilter(field="ma5", operator=">", value=9)])


def test_evaluate_filters_raises_for_missing_field_ref() -> None:
    with pytest.raises(ValueError, match="Screener field not found: ma20"):
        evaluate_filters({"ma5": 10.0}, [ScreenerFilter(field="ma5", operator=">", field_ref="ma20")])


def test_filter_requires_value_or_field_ref() -> None:
    with pytest.raises(ValueError, match="value or field_ref"):
        ScreenerFilter(field="close", operator=">")


def test_apply_sort_supports_descending_and_ascending_fields() -> None:
    rows = [
        {"code": "A", "amount": 100.0, "close": 12.0},
        {"code": "B", "amount": 200.0, "close": 8.0},
        {"code": "C", "amount": 200.0, "close": 10.0},
    ]

    sorted_rows = apply_sort(
        rows,
        [
            ScreenerSort(field="amount", direction="desc"),
            ScreenerSort(field="close", direction="asc"),
        ],
    )

    assert [row["code"] for row in sorted_rows] == ["B", "C", "A"]
