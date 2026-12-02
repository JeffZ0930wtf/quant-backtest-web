from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field

from app.core.secrets import resolve_tushare_token

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10 compatibility
    import tomli as tomllib


PROJECT_ROOT = Path(__file__).resolve().parents[2]


class AppSettings(BaseModel):
    name: str = "quant-backtest-web"
    env: str = "development"


class PathSettings(BaseModel):
    data_dir: Path = Path("data")
    result_dir: Path = Path("results")
    log_dir: Path = Path("logs")
    duckdb_meta_path: Path = Path("db/meta.duckdb")


class TushareSettings(BaseModel):
    token: str = "replace-with-your-token"
    token_source: str = "settings.toml"


class DatabaseSettings(BaseModel):
    url: str = "sqlite:///db/app.sqlite3"


class SchedulerSettings(BaseModel):
    enabled: bool = False
    timezone: str = "Asia/Shanghai"


class Settings(BaseModel):
    app: AppSettings = Field(default_factory=AppSettings)
    paths: PathSettings = Field(default_factory=PathSettings)
    tushare: TushareSettings = Field(default_factory=TushareSettings)
    database: DatabaseSettings = Field(default_factory=DatabaseSettings)
    scheduler: SchedulerSettings = Field(default_factory=SchedulerSettings)

    @property
    def project_root(self) -> Path:
        return PROJECT_ROOT


def _project_path(path: str | os.PathLike[str]) -> Path:
    candidate = Path(path)
    if candidate.is_absolute():
        return candidate
    return PROJECT_ROOT / candidate


def load_settings(config_path: str | os.PathLike[str] | None = None) -> Settings:
    load_dotenv(PROJECT_ROOT / ".env")

    configured_path = config_path or os.getenv("QUANT_CONFIG_PATH", "config/settings.toml")
    settings_path = _project_path(configured_path)

    config_data: dict[str, object] = {}
    if settings_path.exists():
        config_data = tomllib.loads(settings_path.read_text(encoding="utf-8-sig"))

    settings = Settings.model_validate(config_data)

    if env := os.getenv("QUANT_ENV"):
        settings.app.env = env
    if data_dir := os.getenv("QUANT_DATA_DIR"):
        settings.paths.data_dir = Path(data_dir)

    # token 优先级：环境变量 > 设置页写入的 secrets.json > settings.toml > 遗留文件
    token, source = resolve_tushare_token(settings.tushare.token)
    settings.tushare.token = token
    settings.tushare.token_source = source  # type: ignore[misc]

    # 设置页可以就地开关定时任务，写进 secrets.json 以覆盖 toml
    from app.core.secrets import read_secrets

    saved_scheduler = read_secrets().get("scheduler_enabled")
    if isinstance(saved_scheduler, bool):
        settings.scheduler.enabled = saved_scheduler

    return settings


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
