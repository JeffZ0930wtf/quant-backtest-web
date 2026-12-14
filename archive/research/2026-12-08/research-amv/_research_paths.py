"""Stable paths for the historical AMV research tools and their artifacts."""

from __future__ import annotations

import sys
import re
from pathlib import Path


_RESEARCH_ROOT = Path(__file__).resolve().parent
_SCRIPTS_ROOT = next(
    (
        candidate / "scripts"
        for candidate in Path(__file__).resolve().parents
        if (candidate / "scripts" / "_project_paths.py").is_file()
    ),
    None,
)
if _SCRIPTS_ROOT is None:
    raise RuntimeError(f"Could not locate scripts path helper for {_RESEARCH_ROOT}")
if str(_SCRIPTS_ROOT) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_ROOT))

from _project_paths import project_root_for_script  # noqa: E402

PROJECT_ROOT = project_root_for_script(__file__)
RESEARCH_ROOT = _RESEARCH_ROOT
AMV_BT_ROOT = PROJECT_ROOT / "amv_bt"
AMV_BT_DATA_DIR = AMV_BT_ROOT / "data"
AMV_BT_TOKEN_FILE = AMV_BT_ROOT / ".ts_token"
ARTIFACTS_DIR = RESEARCH_ROOT / "artifacts"


def artifact_path(name: str) -> Path:
    """Return an artifact path, creating its ignored output directory as needed."""
    path = ARTIFACTS_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def report_artifact_path(name: str) -> Path:
    """Get a generated report without changing its source template or existing output."""
    target = ARTIFACTS_DIR / name
    if target.exists():
        return target

    template = RESEARCH_ROOT / name
    if not template.is_file():
        raise FileNotFoundError(f"Research report template not found: {template}")

    content = template.read_text(encoding="utf-8")
    content = re.sub(r"(\]\()artifacts/(chart_[^\s)]+\.png)(\))", r"\1\2\3", content)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("x", encoding="utf-8") as stream:
            stream.write(content)
    except FileExistsError:
        pass
    return target
