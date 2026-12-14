"""Generate the single source template for a new decision strategy."""

from __future__ import annotations

from pathlib import Path

from app.strategy_runtime import loader


_TEMPLATE_PATH = Path(__file__).with_name("templates") / "decision_strategy.py.txt"
_KEY_MARKER = "{{key}}"


def generate_strategy_template(key: str) -> str:
    canonical = loader._validated_key(key)
    template = _TEMPLATE_PATH.read_text(encoding="utf-8")
    if template.count(_KEY_MARKER) != 1:
        raise RuntimeError("Decision strategy template must contain one key marker")
    return template.replace(_KEY_MARKER, repr(canonical))


__all__ = ["generate_strategy_template"]
