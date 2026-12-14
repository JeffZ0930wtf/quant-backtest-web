"""Shared locations for configured data and legacy AMV inputs.

The active 0AMV series lives under ``settings.paths.data_dir/series/amv``.
Optional legacy market-price CSVs live under ``data_dir/reference/amv``. An
explicit ``QBW_AMV_BT_DIR`` continues to select an old ``amv_bt/data`` source
for those optional references. :func:`amv_bt_root` remains for the historical
token compatibility path and explicit legacy-source access.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = PROJECT_ROOT.parent


def amv_bt_root() -> Path:
    """返回 amv_bt 目录：优先仓库内，其次同级；都不存在时返回同级候选（供报错用）。"""

    env = os.environ.get("QBW_AMV_BT_DIR", "").strip()
    if env:
        return Path(env)
    nested = PROJECT_ROOT / "amv_bt"
    sibling = PROJECT_ROOT.parent / "amv_bt"
    if nested.is_dir():
        return nested
    if sibling.is_dir():
        return sibling
    return sibling


def amv_bt_data_dir() -> Path:
    """Return the explicitly selected or historical ``amv_bt/data`` source."""

    return amv_bt_root() / "data"


def configured_data_dir(settings: Any) -> Path:
    """Resolve ``settings.paths.data_dir`` against the application's project root."""

    configured = Path(settings.paths.data_dir).expanduser()
    if configured.is_absolute():
        return configured
    return Path(settings.project_root).expanduser() / configured


def amv_series_dir(data_dir: str | Path) -> Path:
    """Return the active 0AMV series directory inside the configured data root."""

    return Path(data_dir).expanduser() / "series" / "amv"


def amv_reference_data_dir(data_dir: str | Path) -> Path:
    """Return optional AMV reference inputs, honoring only an explicit legacy override."""

    legacy_root = os.environ.get("QBW_AMV_BT_DIR", "").strip()
    if legacy_root:
        return Path(legacy_root).expanduser() / "data"
    return Path(data_dir).expanduser() / "reference" / "amv"
