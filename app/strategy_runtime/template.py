"""Generate the single source template for a new decision strategy."""

from __future__ import annotations

from pathlib import Path

from app.strategy_runtime import loader
from app.strategy_runtime.authoring import SourceDraft


_TEMPLATE_PATH = Path(__file__).with_name("templates") / "decision_strategy.py.txt"
_KEY_MARKER = "{{key}}"


def new_strategy_draft(key: str) -> SourceDraft:
    canonical = loader._validated_key(key)
    template = _TEMPLATE_PATH.read_text(encoding="utf-8")
    if template.count(_KEY_MARKER) != 1:
        raise RuntimeError("Decision strategy template must contain one key marker")
    return SourceDraft("strategy", canonical, template.replace(_KEY_MARKER, repr(canonical)))


def generate_strategy_template(key: str) -> str:
    return new_strategy_draft(key).source


__all__ = ["generate_strategy_template", "new_strategy_draft"]
