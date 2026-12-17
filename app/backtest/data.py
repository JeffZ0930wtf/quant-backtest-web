"""Declared, read-only inputs to the single backtest engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from functools import lru_cache
from math import isfinite
from numbers import Integral, Real
from typing import Any, Iterator, Protocol

import pandas as pd

from app.universe.timeline import PoolRequest, ReferenceData


_EVENT_PHASES = {"start", "open", "intrabar", "close", "finish"}


@lru_cache(maxsize=32768)
def _validated_daily_date_token(text: str) -> str:
    """Parse one canonical YYYYMMDD token and cache only successful dates."""
    return datetime.strptime(text, "%Y%m%d").strftime("%Y%m%d")


@dataclass(frozen=True)
class EventTime:
    """Deterministic event position, optionally paired with an observed timestamp."""

    trade_date: str
    phase: str
    sequence: int
    timestamp: datetime | None = None

    def __post_init__(self) -> None:
        if not self.trade_date:
            raise ValueError("event trade_date must not be empty")
        if self.phase not in _EVENT_PHASES:
            raise ValueError(f"unknown event phase: {self.phase}")
        if isinstance(self.sequence, bool) or not isinstance(self.sequence, int) or self.sequence < 0:
            raise ValueError("event sequence must be a nonnegative integer")
        if self.timestamp is not None and (self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None):
            raise ValueError("event timestamp must be timezone-aware")


def normalize_daily_date(value: Any) -> str:
    """Return YYYYMMDD for explicitly supported daily date or midnight forms."""
    if type(value) is str and len(value) == 8 and value.isascii() and value.isdigit():
        try:
            return _validated_daily_date_token(value)
        except ValueError as exc:
            raise ValueError(f"invalid daily date; intraday timestamps are not supported: {value!r}") from exc

    if value is None or value is pd.NaT or value is pd.NA:
        raise ValueError(f"invalid daily date; intraday timestamps are not supported: {value!r}")

    if isinstance(value, pd.Timestamp):
        if value.nanosecond or value.hour or value.minute or value.second or value.microsecond:
            raise ValueError(f"intraday timestamps are not supported by the daily engine: {value!r}")
        return value.strftime("%Y%m%d")
    if isinstance(value, datetime):
        if value.hour or value.minute or value.second or value.microsecond:
            raise ValueError(f"intraday timestamps are not supported by the daily engine: {value!r}")
        return value.strftime("%Y%m%d")
    if isinstance(value, date):
        return value.strftime("%Y%m%d")

    if isinstance(value, bool):
        raise ValueError(f"invalid daily date; intraday timestamps are not supported: {value!r}")
    if isinstance(value, Integral):
        text = str(int(value))
        if len(text) != 8:
            raise ValueError(f"intraday timestamps are not supported by the daily engine: {value!r}")
        try:
            return _validated_daily_date_token(text)
        except ValueError as exc:
            raise ValueError(f"invalid daily date; intraday timestamps are not supported: {value!r}") from exc
    if isinstance(value, Real):
        number = float(value)
        if not isfinite(number) or not number.is_integer():
            raise ValueError(f"invalid daily date; intraday timestamps are not supported: {value!r}")
        return normalize_daily_date(int(number))
    if not isinstance(value, str):
        raise ValueError(f"invalid daily date; intraday timestamps are not supported: {value!r}")

    text = value.strip()
    if len(text) == 8 and text.isdigit():
        date_text = text
    elif (
        len(text) == 10 and text[4] == text[7] and text[4] in {"-", "/"}
        and text[:4].isdigit() and text[5:7].isdigit() and text[8:10].isdigit()
    ):
        date_text = text.replace(text[4], "")
    elif len(text) == 19 and text[4] == "-" and text[7] == "-" and text[10] in {"T", " "}:
        if text[11:] != "00:00:00":
            raise ValueError(f"intraday timestamps are not supported by the daily engine: {value!r}")
        date_text = text[:10].replace("-", "")
    else:
        raise ValueError(f"invalid daily date; intraday timestamps are not supported: {value!r}")

    try:
        return _validated_daily_date_token(date_text)
    except ValueError as exc:
        raise ValueError(f"invalid daily date; intraday timestamps are not supported: {value!r}") from exc

def _validate_window(fields: tuple[str, ...], length: int) -> None:
    if not fields or isinstance(fields, str) or len(set(fields)) != len(fields) or any(
        not isinstance(name, str) or not name.isidentifier() for name in fields
    ):
        raise ValueError("fields must contain distinct column names")
    if type(length) is not int or length < 1:
        raise ValueError("lookback or periods must be a positive integer")


@dataclass(frozen=True)
class BarRequest:
    """Columns and pre-start bars. Execution also needs OHLC and available volume."""

    fields: tuple[str, ...]
    lookback: int

    def __post_init__(self) -> None:
        _validate_window(self.fields, self.lookback)
        unknown = set(self.fields) - {
            "open", "high", "low", "close", "volume", "amount", "adj_factor", "raw_close", "pct_chg",
        }
        if unknown:
            raise ValueError(f"unknown daily fields: {sorted(unknown)}")


@dataclass(frozen=True)
class FeatureRequest:
    """A named daily dataset with its own visible observation window."""

    name: str
    fields: tuple[str, ...]
    lookback: int = 1

    def __post_init__(self) -> None:
        _validate_window(self.fields, self.lookback)


@dataclass(frozen=True)
class FinancialRequest:
    """Number of distinct report periods, after resolving public revisions."""

    fields: tuple[str, ...]
    periods: int
    name: str = "financials"

    def __post_init__(self) -> None:
        _validate_window(self.fields, self.periods)


@dataclass(frozen=True)
class DataRequirements:
    assets: tuple[str, ...] = ()
    universe: str = "explicit"
    price_source: str = "warehouse"
    warmup_bars: int = 120
    series: tuple[str, ...] = ()
    features: tuple[str, ...] = ()
    selection: str | None = None
    bars: BarRequest | None = None
    datasets: tuple[FeatureRequest | FinancialRequest, ...] = ()
    pools: tuple[PoolRequest, ...] = ()
    valuation_indices: tuple[str, ...] = ()
    reference_versions: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if len({p.name for p in self.pools}) != len(self.pools):
            raise ValueError("标的池名称必须唯一")
        names = [*self.features, *(request.name for request in self.datasets)]
        if len(names) != len(set(names)) or any(not name for name in names):
            raise ValueError("feature and dataset names must be nonempty and unique")

    @property
    def bar_warmup(self) -> int:
        return self.bars.lookback if self.bars else self.warmup_bars


class BarSource(Protocol):
    def load(self, keys: list[str]) -> Iterator[tuple[str, pd.DataFrame]]: ...


class Dataset(Protocol):
    def history(self, key: str, cutoff: str | None, event: EventTime) -> pd.DataFrame: ...

    def cross_section(self, keys: list[str], cutoff: str | None, event: EventTime) -> pd.DataFrame: ...


@dataclass
class EngineData:
    bars: dict[str, pd.DataFrame]
    series: dict[str, pd.Series]
    features: dict[str, pd.DataFrame]
    selections: dict[str, pd.DataFrame]
    provenance: dict[str, Any]
    screener: Any | None = None
    bar_source: BarSource | None = None
    datasets: dict[str, Dataset] = field(default_factory=dict)
    references: ReferenceData = field(default_factory=ReferenceData)


__all__ = ["PoolRequest", "BarRequest", "FeatureRequest", "FinancialRequest", "DataRequirements", "EngineData",
           "EventTime", "normalize_daily_date"]
