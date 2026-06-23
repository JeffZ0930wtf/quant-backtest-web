from pathlib import Path

import app.core.config as config_module
from app.core.config import load_settings


def test_load_settings_reads_project_config(tmp_path, monkeypatch) -> None:
    project_root = tmp_path / "project"
    config_dir = project_root / "config"
    config_dir.mkdir(parents=True)
    (config_dir / "settings.toml").write_text(
        """
[app]
name = "quant-backtest-web"
env = "development"

[paths]
data_dir = "local-data"

[scheduler]
timezone = "Asia/Shanghai"
""",
        encoding="utf-8",
    )

    monkeypatch.setattr(config_module, "PROJECT_ROOT", project_root)
    monkeypatch.delenv("QUANT_ENV", raising=False)
    monkeypatch.delenv("QUANT_CONFIG_PATH", raising=False)
    monkeypatch.delenv("QUANT_DATA_DIR", raising=False)
    monkeypatch.delenv("TUSHARE_TOKEN", raising=False)

    settings = load_settings()

    assert settings.app.name == "quant-backtest-web"
    assert settings.app.env == "development"
    assert settings.paths.data_dir == Path("local-data")
    assert settings.scheduler.timezone == "Asia/Shanghai"
