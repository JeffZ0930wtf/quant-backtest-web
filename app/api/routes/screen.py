"""选股接口：按日期跑一次截面筛选（CONTRACT §11、§11.8）。"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.indicators.expression import ExpressionError
from app.screener.presets import get_preset, list_presets
from app.screener.jobs import ScreenJob, screen_jobs
from app.screener.screen import PanelScreener, build_screener

router = APIRouter(tags=["screen"])


class ScreenRequest(BaseModel):
    expression: str = Field(default="", max_length=400)
    preset: Optional[str] = Field(default=None, max_length=40, description="具名选股规则，如 b1（B1选股）")
    as_of: str = Field(min_length=8, max_length=10)
    universe: Any = "all_a"
    order_by: Optional[str] = None
    limit: Optional[int] = Field(
        default=None, ge=0, le=20000, description="省略或 null = 返回全部命中"
    )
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


def _resolve_expression(body: ScreenRequest) -> str:
    """preset 与自定义表达式二选一；preset 的表达式以服务端为准。"""
    expression = (body.expression or "").strip()
    preset_key = (body.preset or "").strip()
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


@router.post("/screen/run")
def run_screen(body: ScreenRequest, request: Request) -> Any:
    screener = _screener(request)
    try:
        expression = _resolve_expression(body)
        result = screener.screen(
            body.as_of,
            expression,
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
            preset=(body.preset or "").strip() or None,
        )
    except ExpressionError as exc:
        return JSONResponse(status_code=400, content={"detail": f"表达式有误：{exc}"})
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    payload = result.to_dict()
    payload["local_codes"] = len(screener.local_codes())
    return payload


def _progress(job: ScreenJob, done: int, total: int) -> None:
    job.advance(done, total)


@router.post("/screen/jobs")
def start_screen_job(body: ScreenRequest, request: Request) -> Any:
    """异步选股：立即返回 job_id，前端用 GET /screen/jobs/{id} 轮询进度与结果。"""
    try:
        _resolve_expression(body)
    except ExpressionError as exc:
        return JSONResponse(status_code=400, content={"detail": f"表达式有误：{exc}"})
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    settings = request.app.state.settings
    data_dir = getattr(settings.paths, "data_dir", None)

    def runner(job: ScreenJob) -> Dict[str, Any]:
        screener = build_screener(data_dir)
        expression = _resolve_expression(body)
        result = screener.screen(
            body.as_of,
            expression,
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
            preset=(body.preset or "").strip() or None,
            progress=lambda done, total: _progress(job, done, total),
        )
        payload = result.to_dict()
        payload["local_codes"] = len(screener.local_codes())
        return payload

    job = screen_jobs.start(runner)
    return {"job_id": job.job_id, "status": job.status}


@router.get("/screen/jobs/{job_id}")
def screen_job_status(job_id: str) -> Any:
    job = screen_jobs.get(job_id)
    if job is None:
        return JSONResponse(status_code=404, content={"detail": f"没有这个选股任务：{job_id}"})
    return job.snapshot()


@router.get("/screen/presets")
def screen_presets() -> Dict[str, Any]:
    """内置具名选股规则（preset）清单。"""
    return {"presets": list_presets()}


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
        "presets": [
            {"key": item["key"], "name": item["name"], "description": item["description"]}
            for item in list_presets()
        ],
        "examples": [
            {"label": "站上 20 日线且放量", "expression": "close > MA(close,20) and volume > MA(volume,20) * 1.5"},
            {"label": "20 日动量前 50", "expression": "ROC(close,20)", "order_by": "score desc"},
            {"label": "回调到 60 日线附近", "expression": "ABS(close / MA(close,60) - 1) < 0.02"},
            {"label": "B1选股（缩量站上知行多空线）", "preset": "b1"},
        ],
    }
