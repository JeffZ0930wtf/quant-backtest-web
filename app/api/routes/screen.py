"""选股接口：按日期跑一次截面筛选（CONTRACT §11）。"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.indicators.expression import ExpressionError
from app.screener.screen import PanelScreener, build_screener

router = APIRouter(tags=["screen"])


class ScreenRequest(BaseModel):
    expression: str = Field(min_length=1, max_length=400)
    as_of: str = Field(min_length=8, max_length=10)
    universe: Any = "all_a"
    order_by: Optional[str] = None
    limit: Optional[int] = Field(default=50, ge=0, le=2000)
    params: Optional[Dict[str, float]] = None
    exclude_st: bool = True
    exclude_suspended: bool = True
    tradable: bool = True
    fields: Optional[List[str]] = None
    boards: Optional[List[str]] = Field(default=None, description="只要这些板块：main/chinext/star/bse/双创")
    exclude_boards: Optional[List[str]] = None


def _screener(request: Request) -> PanelScreener:
    settings = request.app.state.settings
    return build_screener(getattr(settings.paths, "data_dir", None))


@router.post("/screen/run")
def run_screen(body: ScreenRequest, request: Request) -> Any:
    screener = _screener(request)
    try:
        result = screener.screen(
            body.as_of,
            body.expression,
            universe=body.universe,
            order_by=body.order_by,
            limit=body.limit,
            params=body.params,
            exclude_st=body.exclude_st,
            exclude_suspended=body.exclude_suspended,
            tradable=body.tradable,
            fields=body.fields,
            boards=body.boards,
            exclude_boards=body.exclude_boards,
        )
    except ExpressionError as exc:
        return JSONResponse(status_code=400, content={"detail": f"表达式有误：{exc}"})
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    payload = result.to_dict()
    payload["local_codes"] = len(screener.local_codes())
    return payload


@router.get("/screen/fields")
def screen_fields() -> Dict[str, Any]:
    """选股表达式的可用列与函数，给前端做提示。"""
    return {
        "columns": [
            {"name": "open", "label": "开盘价"},
            {"name": "high", "label": "最高价"},
            {"name": "low", "label": "最低价"},
            {"name": "close", "label": "收盘价"},
            {"name": "volume", "label": "成交量"},
            {"name": "amount", "label": "成交额"},
        ],
        "functions": [
            "MA(x,n)",
            "EMA(x,n)",
            "SMA(x,n,m)",
            "STD(x,n)",
            "HHV(x,n)",
            "LLV(x,n)",
            "SUM(x,n)",
            "REF(x,n)",
            "ROC(x,n)",
            "ABS(x)",
            "MAX(a,b)",
            "MIN(a,b)",
            "LOG(x)",
            "SQRT(x)",
            "SIGN(x)",
        ],
        "operators": ["+ - * / ^", "> >= < <= == != and or not"],
        "boards": [
            {"name": "main", "label": "主板"},
            {"name": "chinext", "label": "创业板"},
            {"name": "star", "label": "科创板"},
            {"name": "bse", "label": "北交所"},
            {"name": "shuangchuang", "label": "双创（创业板+科创板）"},
        ],
        "examples": [
            {"label": "站上 20 日线且放量", "expression": "close > MA(close,20) and volume > MA(volume,20) * 1.5"},
            {"label": "20 日动量前 50", "expression": "ROC(close,20)", "order_by": "score desc"},
            {"label": "回调到 60 日线附近", "expression": "ABS(close / MA(close,60) - 1) < 0.02"},
        ],
    }
