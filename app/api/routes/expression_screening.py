"""选股接口：按日期跑一次截面筛选（CONTRACT §11、§11.8）。"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.indicators.expression import ExpressionError
from app.screener.jobs import legacy_job_snapshot, start_screen_job as launch_screen_job
from app.screener.presets import list_presets
from app.screener.requests import ScreenRequest, resolve_expression
from app.screener.screen import PanelScreener, build_screener
from app.screener.workflow import ScreenWorkflow

router = APIRouter(tags=["screen"])


def _screener(request: Request) -> PanelScreener:
    settings = request.app.state.settings
    return build_screener(getattr(settings.paths, "data_dir", None))


def _resolve_expression(body: ScreenRequest) -> str:
    """Keep the historical route import name while resolving in the service layer."""
    return resolve_expression(body)


@router.post("/screen/run")
def run_screen(body: ScreenRequest, request: Request) -> Any:
    try:
        outcome = ScreenWorkflow(request.app.state.settings, request.app.state.task_service).run(
            "expression", body.model_dump(mode="json")
        )
        return outcome.payload
    except ExpressionError as exc:
        return JSONResponse(status_code=400, content={"detail": f"表达式有误：{exc}"})
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})


@router.post("/screen/jobs")
def start_screen_job(body: ScreenRequest, request: Request) -> Any:
    """启动兼容旧轮询结构的后台选股任务。"""
    try:
        launch = launch_screen_job(
            request.app.state.settings,
            request.app.state.task_service,
            mode="expression",
            request=body.model_dump(mode="json"),
        )
    except ExpressionError as exc:
        return JSONResponse(status_code=400, content={"detail": f"表达式有误：{exc}"})
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    return {"job_id": launch.job_id, "status": "running"}


@router.get("/screen/jobs/{job_id}")
def screen_job_status(job_id: str, request: Request) -> Any:
    snapshot = legacy_job_snapshot(request.app.state.settings, request.app.state.task_service, job_id)
    if snapshot is None:
        return JSONResponse(status_code=404, content={"detail": f"没有这个选股任务：{job_id}"})
    return snapshot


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
