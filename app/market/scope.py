from __future__ import annotations

import re
from enum import Enum
from typing import Annotated

from pydantic import BaseModel, Field, model_validator


DateText = Annotated[str, Field(pattern=r"^\d{8}$")]

_CODE_PATTERN = re.compile(r"^(?P<code>\d{6})(?P<suffix>\.(?:SZ|SH))?$")

_STOCK_SUFFIX_BY_PREFIX = {
    "0": ".SZ",
    "2": ".SZ",
    "3": ".SZ",
    "6": ".SH",
    "9": ".SH",
}

_ETF_SUFFIX_BY_PREFIX = {
    "15": ".SZ",
    "16": ".SZ",
    "51": ".SH",
    "56": ".SH",
    "58": ".SH",
}


class AssetType(str, Enum):
    STOCK = "stock"
    ETF = "etf"
    INDEX = "index"
    SECTOR = "sector"


def normalize_security_code(asset_type: AssetType | str, input_text: str) -> str:
    """Return the canonical nine-character code (with exchange suffix) for STOCK/ETF."""
    active_type = asset_type if isinstance(asset_type, AssetType) else AssetType(asset_type)
    if active_type not in {AssetType.STOCK, AssetType.ETF}:
        msg = f"Code normalization is only supported for stock/etf, got: {active_type.value}"
        raise ValueError(msg)

    value = input_text.strip().upper()
    prefix = f"{active_type.value.upper()}:"
    if value.startswith(prefix):
        value = value.split(":", 1)[1].strip()

    # Accept exchange-qualified BSE listings from the stock master. Do not
    # infer a new exchange for bare codes or expand the default trading scope.
    if active_type == AssetType.STOCK and re.fullmatch(r"(?:[48]\d{5}|92\d{4})\.BJ", value):
        return value
    match = _CODE_PATTERN.fullmatch(value)
    if match is None:
        raise ValueError(_code_format_message(active_type))

    code = match.group("code")
    suffix = match.group("suffix")
    if suffix is not None:
        return f"{code}{suffix.upper()}"

    return f"{code}{_infer_exchange_suffix(active_type, code)}"


def _infer_exchange_suffix(asset_type: AssetType, code: str) -> str:
    if asset_type is AssetType.ETF:
        suffix = _ETF_SUFFIX_BY_PREFIX.get(code[:2])
    else:
        suffix = _STOCK_SUFFIX_BY_PREFIX.get(code[:1])
    if suffix is None:
        raise ValueError(_code_format_message(asset_type))
    return suffix


def _code_format_message(asset_type: AssetType) -> str:
    if asset_type is AssetType.ETF:
        return "ETF 代码格式应为 512100 或 512100.SH。"
    return "股票代码格式应为 002074 或 002074.SZ。"


class Frequency(str, Enum):
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    MINUTE = "minute"


class AdjustMode(str, Enum):
    NONE = "none"
    QFQ = "qfq"
    HFQ = "hfq"


class AssetRef(BaseModel):
    asset_type: AssetType
    code: str = Field(min_length=1)

    @model_validator(mode="after")
    def normalize_code(self) -> "AssetRef":
        if self.asset_type in {AssetType.STOCK, AssetType.ETF}:
            self.code = normalize_security_code(self.asset_type, self.code)
        return self

    @property
    def key(self) -> str:
        return f"{self.asset_type.value}:{self.code}"

    @classmethod
    def parse(cls, value: str) -> "AssetRef":
        if ":" not in value:
            from app.assets.normalization import normalize_stock_code

            return normalize_stock_code(value)

        asset_type, code = value.split(":", 1)
        return cls(asset_type=AssetType(asset_type), code=code)


class MarketScope(BaseModel):
    assets: list[AssetRef] = Field(min_length=1)
    start_date: DateText | None = None
    end_date: DateText | None = None
    frequency: Frequency = Frequency.DAILY
    adjust: AdjustMode = AdjustMode.NONE

    @model_validator(mode="after")
    def validate_date_range(self) -> "MarketScope":
        if self.start_date and self.end_date and self.start_date > self.end_date:
            msg = "start_date must be earlier than or equal to end_date."
            raise ValueError(msg)
        return self
