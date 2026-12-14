"""Validated request shape for expression and B1 preset screening."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.indicators.expression import compute, parse_cached
from app.screener.presets import get_preset


class ScreenRequest(BaseModel):
    expression: str = Field(default="", max_length=400)
    preset: Optional[str] = Field(default=None, max_length=40, description="具名选股规则，如 b1（B1选股）")
    as_of: str = Field(min_length=8, max_length=10)
    universe: Any = "all_a"
    order_by: Optional[str] = None
    limit: Optional[int] = Field(default=None, ge=0, le=20000, description="省略或 null = 返回全部命中")
    params: Optional[Dict[str, float]] = None
    exclude_st: bool = True
    exclude_suspended: bool = True
    tradable: bool = True
    fields: Optional[List[str]] = None
    boards: Optional[List[str]] = Field(default=None, description="只要这些板块：main/chinext/star/bse/双创")
    exclude_boards: Optional[List[str]] = None


def resolve_expression(body: ScreenRequest | dict[str, Any]) -> str:
    """Resolve a preset while preserving the historical conflict/error text."""
    request = body if isinstance(body, ScreenRequest) else ScreenRequest.model_validate(body)
    expression = (request.expression or "").strip()
    preset_key = (request.preset or "").strip()
    if not preset_key:
        if not expression:
            raise ValueError("请提供 expression（自定义表达式）或 preset（内置规则，如 b1）")
        return expression
    preset = get_preset(preset_key)
    expected = preset.expression.strip()
    if expression and expression != expected:
        raise ValueError(
            f"使用规则「{preset.name}」时不要同时自定义表达式："
            f"请清空表达式，或把「选股规则」改成「自定义表达式」。"
        )
    return expected


def validate_screen_request(mode: str, request: dict[str, Any]) -> ScreenRequest:
    if mode != "expression":
        raise ValueError("only expression screening is available")
    if not isinstance(request, dict):
        raise ValueError("screen request must be an object")
    parsed = ScreenRequest.model_validate(request)
    expression = resolve_expression(parsed)
    day = parsed.as_of.replace("-", "")
    if len(day) != 8 or not day.isdigit():
        raise ValueError("as_of 必须形如 20200302 或 2020-03-02")
    try:
        datetime.strptime(day, "%Y%m%d")
    except ValueError as exc:
        raise ValueError(f"as_of 不是合法日期：{parsed.as_of}") from exc
    parse_cached(expression)
    params = dict(get_preset(parsed.preset).defaults) if parsed.preset else {}
    params.update(parsed.params or {})
    sample = {
        "trade_date": [day],
        "open": [1.0],
        "high": [1.0],
        "low": [1.0],
        "close": [1.0],
        "volume": [1.0],
        "amount": [1.0],
    }
    import pandas as pd

    compute(expression, pd.DataFrame(sample), params)
    return parsed