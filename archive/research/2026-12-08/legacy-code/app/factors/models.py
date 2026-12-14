from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.market.scope import AssetRef


FactorKind = Literal["static", "market", "window", "indicator"]
FactorStatus = Literal["stable", "experimental", "unavailable"]
FieldValue = float | int | str | bool | None


class FactorRequest(BaseModel):
    id: str = Field(min_length=1)
    kind: FactorKind
    params: dict[str, Any] = Field(default_factory=dict)
    alias: str | None = None


class FactorDefinition(BaseModel):
    id: str
    kind: FactorKind
    name: str
    description: str
    default_params: dict[str, Any] = Field(default_factory=dict)
    output_fields: list[str] = Field(default_factory=list)
    required_bars: int = 0
    status: FactorStatus = "stable"


class ResolvedFactorRequest(BaseModel):
    request: FactorRequest
    definition: FactorDefinition
    params: dict[str, Any]
    output_fields: list[str]


class FactorRow(BaseModel):
    asset: AssetRef
    fields: dict[str, FieldValue]


class FactorResult(BaseModel):
    trade_date: str
    rows: list[FactorRow]
    warnings: list[str] = Field(default_factory=list)
