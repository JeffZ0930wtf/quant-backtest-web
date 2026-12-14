"""Small registry for strategy-declared, read-only backtest inputs."""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Callable, Literal, Mapping

import pandas as pd

from app.backtest.data import DataRequirements
from app.market.scope import MarketScope


ProviderKind = Literal["bars", "series", "feature", "selection", "dataset"]
Provider = Callable[["ProviderContext"], "ProviderResult"]


@dataclass(frozen=True)
class ProviderResult:
    """One provider's value and immutable input provenance."""

    value: Any
    provider_id: str
    provider_version: str
    input_identities: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    excluded_assets: tuple[dict[str, str], ...] = field(default_factory=tuple)
    bar_source: Any | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.provider_id, str) or not self.provider_id.strip():
            raise ValueError("provider_id must be a nonempty string")
        if not isinstance(self.provider_version, str) or not self.provider_version.strip():
            raise ValueError("provider_version must be a nonempty string")
        identities = _records(self.input_identities, "input_identities")
        excluded = _records(self.excluded_assets, "excluded_assets")
        if any(not isinstance(item.get("asset"), str) or not isinstance(item.get("reason"), str) for item in excluded):
            raise ValueError("excluded_assets entries must include string asset and reason fields")
        object.__setattr__(self, "input_identities", identities)
        object.__setattr__(self, "excluded_assets", excluded)


@dataclass(frozen=True)
class ProviderContext:
    """Read-only preparation inputs supplied to a provider callback."""

    name: str
    requirements: DataRequirements
    scope: MarketScope
    settings: Any
    bars: Mapping[str, pd.DataFrame]
    features: Mapping[str, pd.DataFrame]
    read_context: Any


class InputProviderRegistry:
    """Resolve named providers without strategy-specific preparation branches."""

    _KINDS = frozenset({"bars", "series", "feature", "selection", "dataset"})

    def __init__(self) -> None:
        self._providers: dict[tuple[str, str], Provider] = {}

    def register(self, kind: ProviderKind | str, name: str, provider: Provider) -> None:
        active_kind = str(kind)
        active_name = str(name).strip()
        if active_kind not in self._KINDS:
            raise ValueError(f"unsupported provider kind: {active_kind!r}")
        if not active_name:
            raise ValueError("provider name must be nonempty")
        if not callable(provider):
            raise TypeError("provider must be callable")
        key = (active_kind, active_name)
        if key in self._providers:
            raise ValueError(f"duplicate {active_kind} provider {active_name!r}")
        self._providers[key] = provider

    def resolve(self, kind: ProviderKind | str, name: str) -> Provider:
        key = (str(kind), str(name))
        try:
            return self._providers[key]
        except KeyError as exc:
            raise ValueError(f"unknown {key[0]} provider {key[1]!r}") from exc


def provider_context(
    *,
    name: str,
    requirements: DataRequirements,
    scope: MarketScope,
    settings: Any,
    bars: Mapping[str, pd.DataFrame],
    features: Mapping[str, pd.DataFrame],
    read_context: Any,
) -> ProviderContext:
    """Build a context with immutable mappings and detached frames."""
    prepared_bars = {key: frame.copy(deep=True) for key, frame in bars.items()}
    prepared_features = {key: frame.copy(deep=True) for key, frame in features.items()}
    return ProviderContext(
        name=name,
        requirements=requirements,
        scope=scope,
        settings=settings,
        bars=MappingProxyType(prepared_bars),
        features=MappingProxyType(prepared_features),
        read_context=read_context,
    )


def _records(values: Any, field_name: str) -> tuple[dict[str, Any], ...]:
    if values is None:
        return ()
    if not isinstance(values, (tuple, list)):
        raise TypeError(f"{field_name} must be a list or tuple of mappings")
    result: list[dict[str, Any]] = []
    for value in values:
        if not isinstance(value, Mapping):
            raise TypeError(f"{field_name} entries must be mappings")
        result.append(dict(value))
    return tuple(result)


__all__ = ["InputProviderRegistry", "ProviderContext", "ProviderKind", "Provider", "ProviderResult", "provider_context"]
