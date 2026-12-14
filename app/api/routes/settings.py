"""设置页后端：tushare token 的读写与连通性测试、定时任务开关。

写入位置 ``config/secrets.json``（不进版本库），优先级见 ``app/core/secrets.py``。
所有接口都不会回显完整 token，只回显掩码。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.backtest.environment import (
    deserialize_environment,
    load_default_environment_with_source,
    save_default_environment,
    serialize_environment,
)
from app.core.config import PROJECT_ROOT, Settings, get_settings
from app.core.secrets import (
    SECRETS_PATH,
    mask_token,
    read_secrets,
    resolve_tushare_token,
    write_secrets,
)
from app.signals.scheduler import (
    scheduler_snapshot,
    start_scheduler,
    stop_scheduler,
)

router = APIRouter(tags=["settings"])

TUSHARE_API = "http://api.tushare.pro"


class SettingsPatch(BaseModel):
    tushare_token: str | None = Field(
        default=None, description="新的 tushare token；传空字符串表示清除"
    )
    scheduler_enabled: bool | None = None


class TokenTestRequest(BaseModel):
    token: str | None = None


class EngineEnvironmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    environment: dict[str, object]


def _settings_view(settings: Settings) -> dict[str, object]:
    # 不要再用 settings.tushare.token 反查来源：它已经是解析后的值，当 fallback 传进去
    # 会永远命中「settings.toml」分支。来源以启动时 settle 的 token_source 为准。
    token = settings.tushare.token
    source = (settings.tushare.token_source or "").strip()
    if not token:
        source = "none"
    elif not source:
        source = "settings.toml"
    env_locked = source == "env"
    scheduler = scheduler_snapshot()
    scheduler["enabled"] = bool(settings.scheduler.enabled)
    return {
        "app": {"name": settings.app.name, "env": settings.app.env},
        "paths": {
            "data_dir": str(settings.paths.data_dir),
            "result_dir": str(settings.paths.result_dir),
            "secrets_file": str(SECRETS_PATH.relative_to(PROJECT_ROOT)),
        },
        "tushare": {
            "has_token": bool(token),
            "token_masked": mask_token(token),
            "source": source,
            # 环境变量优先级最高：这时设置页只能提示，不能真正覆盖
            "locked_by_env": env_locked,
            "editable": not env_locked,
        },
        "scheduler": scheduler,
    }


def _apply_token(token: str) -> None:
    """写盘 + 立刻把运行中的 settings 对象改成新值（路由都读 app.state.settings）。"""
    if token:
        write_secrets({"tushare_token": token})
    else:
        payload = read_secrets()
        payload.pop("tushare_token", None)
        SECRETS_PATH.parent.mkdir(parents=True, exist_ok=True)
        SECRETS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _probe_token(token: str) -> dict[str, object]:
    if not token or token == "replace-with-your-token":
        return {"ok": False, "message": "token 为空"}
    body = json.dumps(
        {
            "api_name": "trade_cal",
            "token": token,
            "params": {"exchange": "SSE", "start_date": "20260101", "end_date": "20260131"},
            "fields": "cal_date,is_open",
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        TUSHARE_API, data=body, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as resp:  # noqa: S310 - 固定 http 地址
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return {"ok": False, "message": f"请求失败：{exc}"}
    if payload.get("code") != 0:
        return {"ok": False, "message": str(payload.get("msg") or "tushare 返回错误")}
    data = payload.get("data") or {}
    rows = len(data.get("items") or [])
    return {"ok": rows > 0, "message": f"连接正常，返回 {rows} 行交易日历", "rows": rows}


@router.get("/settings")
def read_settings(request: Request) -> dict[str, object]:
    return _settings_view(request.app.state.settings)


@router.get("/settings/engine-environment")
def read_engine_environment(request: Request) -> Any:
    try:
        environment, source = load_default_environment_with_source(request.app.state.settings)
    except (TypeError, ValueError) as exc:
        return JSONResponse(status_code=500, content={"detail": str(exc)})
    return {"environment": serialize_environment(environment), "source": source}


@router.put("/settings/engine-environment")
def update_engine_environment(body: EngineEnvironmentIn, request: Request) -> Any:
    try:
        environment = deserialize_environment(body.environment)
        saved = save_default_environment(request.app.state.settings, environment)
    except (TypeError, ValueError) as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    except OSError as exc:
        return JSONResponse(status_code=500, content={"detail": f"Cannot save engine environment: {exc}"})
    return {"environment": serialize_environment(saved), "source": "stored"}


@router.put("/settings")
async def update_settings(patch: SettingsPatch, request: Request) -> dict[str, object]:
    # async 的原因：AsyncIOScheduler.start() 必须在事件循环线程里调用，
    # 同步路由会跑在线程池里，直接抛 RuntimeError: no running event loop。
    settings: Settings = request.app.state.settings

    if patch.tushare_token is not None:
        token = patch.tushare_token.strip()
        _apply_token(token)
        settings.tushare.token = token
        settings.tushare.token_source = "secrets.json" if token else "none"
        get_settings.cache_clear()

    if patch.scheduler_enabled is not None:
        settings.scheduler.enabled = bool(patch.scheduler_enabled)
        write_secrets({"scheduler_enabled": bool(patch.scheduler_enabled)})
        if settings.scheduler.enabled:
            start_scheduler(settings)
        else:
            stop_scheduler()

    return _settings_view(settings)


@router.post("/settings/tushare/test")
def test_tushare_token(payload: TokenTestRequest, request: Request) -> dict[str, object]:
    settings: Settings = request.app.state.settings
    token = (payload.token or "").strip() or resolve_tushare_token(settings.tushare.token)[0]
    result = _probe_token(token)
    result["source"] = "input" if (payload.token or "").strip() else settings.tushare.token_source
    return result
