from __future__ import annotations

import pytest

from app.assets.normalization import normalize_stock_code
from app.market.scope import AssetRef


@pytest.mark.parametrize(
    ("value", "expected_key"),
    [
        ("002074", "stock:002074.SZ"),
        ("300750", "stock:300750.SZ"),
        ("600000", "stock:600000.SH"),
        ("900901", "stock:900901.SH"),
        ("002074.SZ", "stock:002074.SZ"),
        ("600000.SH", "stock:600000.SH"),
        ("stock:000001.SZ", "stock:000001.SZ"),
        (" 002074 ", "stock:002074.SZ"),
    ],
)
def test_normalize_stock_code_accepts_natural_a_share_inputs(value: str, expected_key: str) -> None:
    assert normalize_stock_code(value).key == expected_key


@pytest.mark.parametrize("value", ["", "12345", "1234567", "abc123", "430047", "002074.BJ", "index:000001.SH"])
def test_normalize_stock_code_rejects_unsupported_inputs(value: str) -> None:
    with pytest.raises(ValueError):
        normalize_stock_code(value)


def test_asset_ref_parse_accepts_existing_and_natural_stock_formats() -> None:
    assert AssetRef.parse("stock:000001.SZ").key == "stock:000001.SZ"
    assert AssetRef.parse("000001").key == "stock:000001.SZ"
    assert AssetRef.parse("600000").key == "stock:600000.SH"
