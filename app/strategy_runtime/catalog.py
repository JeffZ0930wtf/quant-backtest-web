from __future__ import annotations

from typing import Any

from app.strategy_runtime.loader import load_strategy, list_sources, source_info


def list_strategies() -> list[dict[str, Any]]:
    """Return the active source catalog with one editable representation per strategy."""
    return list_sources()


def get_strategy(name: str, params: dict[str, Any] | None = None) -> Any:
    return load_strategy(name, params)


def get_strategy_parameters(name: str) -> dict[str, Any]:
    strategy = load_strategy(name)
    return dict(strategy.default_params)


def get_strategy_info(name: str) -> dict[str, Any]:
    return source_info(name)


__all__ = ["list_strategies", "get_strategy", "get_strategy_parameters", "get_strategy_info"]

