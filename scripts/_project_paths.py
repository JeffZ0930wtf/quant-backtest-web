"""Shared project-root discovery for categorized script entrypoints."""

from __future__ import annotations

from pathlib import Path


def project_root_for_script(script_file: str | Path) -> Path:
    """Find the repository root by its stable source directories."""
    script_path = Path(script_file).resolve()
    for candidate in script_path.parents:
        if (candidate / "app").is_dir() and (candidate / "scripts").is_dir():
            return candidate
    raise RuntimeError(f"Could not locate project root for {script_path}")


def resolve_project_relative_path(path: str | Path, project_root: str | Path) -> Path:
    """Anchor configured relative paths at the project; preserve absolute paths."""
    configured_path = Path(path).expanduser()
    if configured_path.is_absolute():
        return configured_path
    return Path(project_root) / configured_path
