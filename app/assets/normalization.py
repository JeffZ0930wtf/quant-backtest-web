from __future__ import annotations

import re

from app.market.scope import AssetRef, AssetType


_STOCK_CODE_PATTERN = re.compile(r"^(?P<code>\d{6})(?P<suffix>\.(SZ|SH))?$", re.IGNORECASE)


def normalize_stock_code(input_text: str) -> AssetRef:
    value = input_text.strip().upper()
    if value.startswith("STOCK:"):
        value = value.split(":", 1)[1]

    match = _STOCK_CODE_PATTERN.fullmatch(value)
    if not match:
        msg = "股票代码格式应为 002074 或 002074.SZ。"
        raise ValueError(msg)

    code = match.group("code")
    suffix = match.group("suffix")
    if suffix is None:
        suffix = _infer_market_suffix(code)

    return AssetRef(asset_type=AssetType.STOCK, code=f"{code}{suffix.upper()}")


def _infer_market_suffix(code: str) -> str:
    if code.startswith(("0", "2", "3")):
        return ".SZ"
    if code.startswith(("6", "9")):
        return ".SH"
    msg = f"Cannot infer A-share market suffix for stock code: {code}"
    raise ValueError(msg)
