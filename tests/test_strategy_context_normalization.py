from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.backtest.context import StrategyContext
from app.backtest.costs import TradeCost


def _context(cost: TradeCost) -> StrategyContext:
    return StrategyContext(
        SimpleNamespace(strategy=SimpleNamespace(params={}), cost=cost),
        "20260102",
        "20260102",
        "open",
    )


def test_normalize_quantity_uses_engine_lot_and_below_minimum_policy() -> None:
    context = _context(TradeCost(lot_size=100, allow_fractional=False))

    assert context.normalize_quantity(100) == 100
    assert context.normalize_quantity(50) == 0
    assert context.normalize_quantity(50, available_quantity=100, below_minimum="all") == 100
    assert context.normalize_quantity(100, available_quantity=300) == 100


def test_normalize_quantity_allows_tail_only_when_quantity_reaches_full_exit() -> None:
    context = _context(TradeCost(lot_size=100, allow_fractional=False))

    assert context.normalize_quantity(200, available_quantity=250) == 200
    assert context.normalize_quantity(300, available_quantity=250) == 250
    assert context.normalize_quantity(
        300, available_quantity=250, allow_full_exit=False
    ) == 0


def test_normalize_quantity_uses_fractional_engine_setting() -> None:
    context = _context(TradeCost(lot_size=100, allow_fractional=True))

    assert context.normalize_quantity(35) == 35
    assert context.normalize_quantity(125, available_quantity=100) == 100


@pytest.mark.parametrize("quantity", [-1, float("nan"), float("inf")])
def test_normalize_quantity_rejects_negative_or_non_finite_values(quantity: float) -> None:
    context = _context(TradeCost())

    with pytest.raises(ValueError, match="finite nonnegative"):
        context.normalize_quantity(quantity)


def test_normalize_quantity_requires_upper_bound_for_below_minimum_all() -> None:
    context = _context(TradeCost())

    with pytest.raises(ValueError, match="available_quantity"):
        context.normalize_quantity(1, below_minimum="all")
