from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.market.scope import AssetRef, DateText


UniverseType = Literal["manual", "all_a"]


class UniverseDefinition(BaseModel):
    type: UniverseType = "manual"
    codes: list[str] = Field(default_factory=list)
    exchanges: list[str] = Field(default_factory=list)
    markets: list[str] = Field(default_factory=list)
    industries: list[str] = Field(default_factory=list)
    exclude_st: bool = True
    local_data_only: bool = True
    min_list_days: int | None = None
    max_universe_size: int = Field(default=500, ge=1)

    @model_validator(mode="after")
    def validate_universe(self) -> "UniverseDefinition":
        if self.type == "manual" and not self.codes:
            msg = "manual universe requires at least one code"
            raise ValueError(msg)
        return self


class UniverseResult(BaseModel):
    trade_date: DateText
    assets: list[AssetRef]
    raw_count: int
    filtered_count: int
    warnings: list[str] = Field(default_factory=list)
