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
    color: str | None = None


class IndicatorResult(BaseModel):
    id: str
    name: str
    series: list[IndicatorSeries]
    warnings: list[str] = Field(default_factory=list)


class CustomIndicatorRequest(BaseModel):
    """用户自定义指标：一条表达式 = 一条线（可叠加主图或单独副图）。

    ``expression`` 只允许算术与白名单函数（见 ``app.indicators.expression``），
    例如 ``close / MA(close, 60) - 1``。
    """

    key: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_\-\u4e00-\u9fa5]+$")
    expression: str = Field(min_length=1, max_length=400)
    label: str | None = Field(default=None, max_length=40)
    location: IndicatorLocation = "overlay"
    type: IndicatorSeriesType = "line"
    color: str | None = Field(default=None, max_length=24)
    scale: IndicatorScale | None = None
    params: dict[str, float] = Field(default_factory=dict)


class ChartDataRequest(BaseModel):
    asset: AssetRef
    start_date: DateText | None = None
    end_date: DateText | None = None
    frequency: Frequency = Frequency.DAILY
    adjust: AdjustMode = AdjustMode.NONE
    overlays: list[IndicatorRequest] = Field(default_factory=list)
    panes: list[IndicatorRequest] = Field(default_factory=list, max_length=6)
    custom: list[CustomIndicatorRequest] = Field(default_factory=list, max_length=8)
    # 只取最后 N 根 bar（指标仍在完整历史上计算，避免 MA 开头一片空洞）
    bars: int | None = Field(default=None, ge=1, le=10000)

    @model_validator(mode="after")
    def validate_phase_one_contract(self) -> "ChartDataRequest":
        if self.asset.asset_type == AssetType.SECTOR:
            msg = "asset_type=sector 暂不支持画图（个股/指数/ETF 可用）"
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
        self._reject_duplicates(self.overlays, "overlay")
        self._reject_duplicates(self.panes, "pane")
        keys = [item.key for item in self.custom]
        if len(keys) != len(set(keys)):
            msg = "duplicate custom indicator keys are not allowed"
            raise ValueError(msg)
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
