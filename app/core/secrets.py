"""本机可写的密钥文件（目前只有 tushare token）。

优先级（高 → 低）：

1. 环境变量 ``TUSHARE_TOKEN``
2. ``config/secrets.json``（设置页写入，权限 0600 尽力而为）
3. ``config/settings.toml`` 的 ``[tushare] token``
4. 兜底：``../amv_bt/.ts_token``（早期脚本留下的文件）

写入用「临时文件 + os.replace」，避免把配置写坏。
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from app.core.paths import amv_bt_root

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SECRETS_PATH = PROJECT_ROOT / "config" / "secrets.json"


def _read_json(path: Path) -> dict[str, object]:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    return payload if isinstance(payload, dict) else {}


def read_secrets(path: Path | None = None) -> dict[str, object]:
    return _read_json(path or SECRETS_PATH)


def write_secrets(patch: dict[str, object], path: Path | None = None) -> dict[str, object]:
    target = path or SECRETS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = read_secrets(target)
    payload.update(patch)
    fd, tmp_name = tempfile.mkstemp(prefix=".secrets-", suffix=".json", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp_name, target)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return payload


def legacy_token_file() -> Path:
    return amv_bt_root() / ".ts_token"


def resolve_tushare_token(fallback: str = "") -> tuple[str, str]:
    """返回 (token, 来源)。来源用于设置页展示，不要给前端看完整 token。"""
    env_token = os.environ.get("TUSHARE_TOKEN", "").strip()
    if env_token:
        return env_token, "env"
    saved = str(read_secrets().get("tushare_token", "") or "").strip()
    if saved:
        return saved, "secrets.json"
    if fallback.strip() and fallback.strip() != "replace-with-your-token":
        return fallback.strip(), "settings.toml"
    legacy = legacy_token_file()
    if legacy.exists():
        token = legacy.read_text(encoding="utf-8").strip()
        if token:
            return token, "amv_bt/.ts_token"
    return "", "none"


def mask_token(token: str) -> str:
    if not token:
        return ""
    if len(token) <= 10:
        return token[0] + "*" * (len(token) - 1)
    return f"{token[:4]}…{token[-4:]}"
