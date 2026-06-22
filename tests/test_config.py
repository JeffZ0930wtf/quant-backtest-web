from pathlib import Path

from app.core.config import load_settings


def test_load_settings_reads_project_config() -> None:
    settings = load_settings()

    assert settings.app.name == "quant-backtest-web"
    assert settings.app.env == "development"
    assert settings.paths.data_dir == Path("E:/quant-backtest-web/data")
    assert settings.scheduler.timezone == "Asia/Shanghai"
