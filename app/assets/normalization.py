from __future__ import annotations

from app.market.scope import AssetRef, AssetType, normalize_security_code


def normalize_asset_code(
    input_text: str,
    *,
    asset_type: AssetType = AssetType.STOCK,
) -> AssetRef:
    """Normalize a stock or ETF code into an ``AssetRef`` with exchange suffix."""
    code = normalize_security_code(asset_type, input_text)
    return AssetRef(asset_type=asset_type, code=code)


def normalize_stock_code(input_text: str) -> AssetRef:
    """Backwards-compatible stock-only entry point."""
    return normalize_asset_code(input_text, asset_type=AssetType.STOCK)
