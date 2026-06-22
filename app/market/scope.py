from __future__ import annotations

from enum import Enum
from typing import Annotated

from pydantic import BaseModel, Field, model_validator


DateText = Annotated[str, Field(pattern=r"^\d{8}$")]


class AssetType(str, Enum):
    STOCK = "stock"
    INDEX = "index"
    SECTOR = "sector"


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

    @property
    def key(self) -> str:
        return f"{self.asset_type.value}:{self.code}"

    @classmethod
    def parse(cls, value: str) -> "AssetRef":
        if ":" not in value:
            msg = "Asset must use '<asset_type>:<code>' format."
            raise ValueError(msg)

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
