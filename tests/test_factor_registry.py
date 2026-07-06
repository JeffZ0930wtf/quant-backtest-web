from __future__ import annotations

import pytest

from app.factors.models import FactorRequest
from app.factors.registry import get_factor_definition, resolve_factor_request


def test_registry_returns_avg_amount_definition() -> None:
    definition = get_factor_definition("avg_amount")

    assert definition.id == "avg_amount"
    assert definition.kind == "window"
    assert definition.default_params == {"window": 20}
    assert definition.required_bars == 20
    assert definition.status == "stable"


def test_unavailable_market_value_factor_is_rejected() -> None:
    with pytest.raises(ValueError, match="Factor total_mv is defined but unavailable"):
        resolve_factor_request(FactorRequest(id="total_mv", kind="static"))


def test_alias_prefixes_multi_output_indicator_fields() -> None:
    resolved = resolve_factor_request(FactorRequest(id="macd", kind="indicator", alias="fast"))

    assert resolved.output_fields == ["fast_dif", "fast_dea", "fast_macd"]
