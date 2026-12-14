from __future__ import annotations

from collections.abc import Iterable
from functools import cmp_to_key

from app.screener.models import FieldValue, ScreenerFilter, ScreenerSort


def evaluate_filters(row: dict[str, FieldValue], filters: Iterable[ScreenerFilter]) -> bool:
    return all(_evaluate_filter(row, item) for item in filters)


def apply_sort(
    rows: list[dict[str, FieldValue]],
    sort_rules: Iterable[ScreenerSort],
) -> list[dict[str, FieldValue]]:
    rules = list(sort_rules)
    if not rules:
        return list(rows)
    return sorted(rows, key=cmp_to_key(lambda left, right: _compare_rows(left, right, rules)))


def _evaluate_filter(row: dict[str, FieldValue], item: ScreenerFilter) -> bool:
    left = _field_value(row, item.field)
    right = _field_value(row, item.field_ref) if item.field_ref else item.value
    if item.operator == ">":
        return left is not None and right is not None and left > right
    if item.operator == ">=":
        return left is not None and right is not None and left >= right
    if item.operator == "<":
        return left is not None and right is not None and left < right
    if item.operator == "<=":
        return left is not None and right is not None and left <= right
    if item.operator == "==":
        return left == right
    if item.operator == "!=":
        return left != right
    msg = f"Unsupported screener operator: {item.operator}"
    raise ValueError(msg)


def _field_value(row: dict[str, FieldValue], field: str | None) -> FieldValue:
    if field is None:
        return None
    if field not in row:
        msg = f"Screener field not found: {field}"
        raise ValueError(msg)
    return row[field]


def _compare_rows(
    left: dict[str, FieldValue],
    right: dict[str, FieldValue],
    rules: list[ScreenerSort],
) -> int:
    for rule in rules:
        left_value = _field_value(left, rule.field)
        right_value = _field_value(right, rule.field)
        compared = _compare_values(left_value, right_value)
        if compared != 0:
            return compared if rule.direction == "asc" else -compared
    return 0


def _compare_values(left: FieldValue, right: FieldValue) -> int:
    if left is None and right is None:
        return 0
    if left is None:
        return 1
    if right is None:
        return -1
    if left < right:
        return -1
    if left > right:
        return 1
    return 0
