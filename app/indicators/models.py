from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.market.scope import AdjustMode, AssetRef, AssetType, DateText, Frequency


IndicatorLocation = Literal["overlay", "pane"]
IndicatorSeriesType = Literal["line", "bar", "histogram"]
IndicatorScale = Literal["price", "volume", "amount", "independent"]


class IndicatorOutput(BaseModel):
    id: str
    label: str
    type: IndicatorSeriesType
    scale: IndicatorScale


class IndicatorDefinition(BaseModel):
    id: str
    name: str
    allowed_locations: list[IndicatorLocation]
    default_location: IndicatorLocation
    default_params: dict[str, Any] = Field(default_factory=dict)
    outputs: list[IndicatorOutput]


class IndicatorRequest(BaseModel):
    id: str
    params: dict[str, Any] = Field(default_factory=dict)


class IndicatorSeries(BaseModel):
    id: str
    label: str
    type: IndicatorSeriesType
    scale: IndicatorScale
    points: list[dict[str, str | float | None]]


class IndicatorResult(BaseModel):
    id: str
    name: str
    series: list[IndicatorSeries]
    warnings: list[str] = Field(default_factory=list)


class ChartDataRequest(BaseModel):
    asset: AssetRef
    start_date: DateText | None = None
    end_date: DateText | None = None
    frequency: Frequency = Frequency.DAILY
    adjust: AdjustMode = AdjustMode.NONE
    overlays: list[IndicatorRequest] = Field(default_factory=list)
    panes: list[IndicatorRequest] = Field(min_length=1, max_length=4)

    @model_validator(mode="after")
    def validate_phase_one_contract(self) -> "ChartDataRequest":
        if self.asset.asset_type != AssetType.STOCK:
            msg = "asset_type must be stock in phase 1"
            raise ValueError(msg)
        if not self.asset.code.strip():
            msg = "asset code cannot be empty"
            raise ValueError(msg)
        if self.start_date and self.end_date and self.start_date > self.end_date:
            msg = "start_date must be earlier than or equal to end_date"
            raise ValueError(msg)
        if self.frequency != Frequency.DAILY:
            msg = "frequency must be daily in phase 1"
            raise ValueError(msg)
        if self.adjust != AdjustMode.NONE:
            msg = "adjust must be none in phase 1"
            raise ValueError(msg)
        self._reject_duplicates(self.overlays, "overlay")
        self._reject_duplicates(self.panes, "pane")
        return self

    @staticmethod
    def _reject_duplicates(indicators: list[IndicatorRequest], label: str) -> None:
        ids = [item.id for item in indicators]
        if len(ids) != len(set(ids)):
            msg = f"duplicate {label} indicators are not allowed"
            raise ValueError(msg)


class ChartDataResponse(BaseModel):
    asset: AssetRef
    start_date: str
    end_date: str
    frequency: Frequency
    adjust: AdjustMode
    candles: list[dict[str, str | float | None]]
    overlays: list[IndicatorResult]
    panes: list[IndicatorResult]
    meta: dict[str, str | int]
    warnings: list[str]
