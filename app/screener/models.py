from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.factors.models import FactorRequest
from app.indicators.models import IndicatorRequest
from app.market.scope import AssetRef, DateText


FilterOperator = Literal[">", ">=", "<", "<=", "==", "!="]
SortDirection = Literal["asc", "desc"]
UniverseType = Literal["manual", "all_a"]
FieldValue = float | int | str | bool | None


class ScreenerUniverse(BaseModel):
    type: UniverseType = "manual"
    codes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_universe(self) -> "ScreenerUniverse":
        if self.type == "manual" and not self.codes:
            msg = "manual universe requires at least one code"
            raise ValueError(msg)
        return self


class ScreenerFilter(BaseModel):
    field: str = Field(min_length=1)
    operator: FilterOperator
    value: FieldValue = None
    field_ref: str | None = None

    @model_validator(mode="after")
    def validate_operand(self) -> "ScreenerFilter":
        has_value = self.value is not None
        has_field_ref = self.field_ref is not None
        if has_value == has_field_ref:
            msg = "Screener filter requires exactly one of value or field_ref"
            raise ValueError(msg)
        return self


class ScreenerSort(BaseModel):
    field: str = Field(min_length=1)
    direction: SortDirection = "desc"


class ScreenerRequest(BaseModel):
    trade_date: DateText
    universe: ScreenerUniverse
    factors: list[FactorRequest] = Field(default_factory=list)
    indicators: list[IndicatorRequest] = Field(default_factory=list)
    filters: list[ScreenerFilter] = Field(default_factory=list)
    sort: list[ScreenerSort] = Field(default_factory=list)
    limit: int = Field(default=50, ge=1, le=500)


class ScreenerCandidate(BaseModel):
    asset: AssetRef
    rank: int
    fields: dict[str, FieldValue]


class ScreenerResponse(BaseModel):
    trade_date: str
    universe_count: int
    candidate_count: int
    results: list[ScreenerCandidate]
    warnings: list[str] = Field(default_factory=list)
