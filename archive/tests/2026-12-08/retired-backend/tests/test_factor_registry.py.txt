from __future__ import annotations

from app.factors.models import FactorRequest
from app.factors.registry import get_factor_definition, resolve_factor_request


def test_registry_returns_avg_amount_definition() -> None:
    definition = get_factor_definition("avg_amount")

    assert definition.id == "avg_amount"
    assert definition.kind == "window"
    assert definition.default_params == {"window": 20}
    assert definition.required_bars == 20
    assert definition.status == "stable"


def test_market_value_factor_is_stable_and_resolvable() -> None:
    definition = get_factor_definition("total_mv")

    assert definition.kind == "static"
    assert definition.status == "stable"
    assert resolve_factor_request(FactorRequest(id="total_mv", kind="static")).output_fields == ["total_mv"]


def test_alias_prefixes_multi_output_indicator_fields() -> None:
    resolved = resolve_factor_request(FactorRequest(id="macd", kind="indicator", alias="fast"))

    assert resolved.output_fields == ["fast_dif", "fast_dea", "fast_macd"]
