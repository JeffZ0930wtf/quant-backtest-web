"""Small per-series indicator states for chronological backtest updates.

The objects here know about numeric operations only. Callers decide which
series to maintain and how their results participate in strategy rules.
"""

from __future__ import annotations

from collections import deque
import math

import numpy as np


def _as_float(value: object, *, finite_only: bool = False) -> float:
    if value is None:
        return math.nan
    try:
        result = float(value)
    except (TypeError, ValueError):
        return math.nan
    return math.nan if finite_only and not math.isfinite(result) else result


class RollingMean:
    """Exact fixed-window rolling mean state using pandas' compensated updates."""

    def __init__(self, window: int, *, min_periods: int | None = None) -> None:
        if isinstance(window, bool) or not isinstance(window, int) or window <= 0:
            raise ValueError("window must be a positive integer")
        if min_periods is None:
            min_periods = window
        if isinstance(min_periods, bool) or not isinstance(min_periods, int) or not 0 <= min_periods <= window:
            raise ValueError("min_periods must be between zero and window")
        self.window = window
        self.min_periods = min_periods
        self._values: deque[float] = deque()
        self._nobs = 0
        self._negative = 0
        self._sum = 0.0
        self._compensation_add = 0.0
        self._compensation_remove = 0.0
        self._consecutive = 0
        self._previous = math.nan

    def update(self, value: object) -> float:
        current = _as_float(value, finite_only=True)
        if len(self._values) == self.window:
            self._remove(self._values.popleft())
        self._values.append(current)
        self._add(current)

        if self._nobs < self.min_periods or self._nobs == 0:
            return math.nan
        result = self._sum / float(self._nobs)
        if self._consecutive >= self._nobs:
            return self._previous
        if self._negative == 0 and result < 0:
            return 0.0
        if self._negative == self._nobs and result > 0:
            return 0.0
        return result

    def _add(self, value: float) -> None:
        if value != value:
            return
        self._nobs += 1
        adjusted = value - self._compensation_add
        total = self._sum + adjusted
        self._compensation_add = total - self._sum - adjusted
        self._sum = total
        if math.copysign(1.0, value) < 0:
            self._negative += 1
        if value == self._previous:
            self._consecutive += 1
        else:
            self._consecutive = 1
        self._previous = value

    def _remove(self, value: float) -> None:
        if value != value:
            return
        self._nobs -= 1
        adjusted = -value - self._compensation_remove
        total = self._sum + adjusted
        self._compensation_remove = total - self._sum - adjusted
        self._sum = total
        if math.copysign(1.0, value) < 0:
            self._negative -= 1


class RollingMax:
    """Fixed-window rolling maximum state, ignoring NaN values."""

    def __init__(self, window: int, *, min_periods: int | None = None) -> None:
        if isinstance(window, bool) or not isinstance(window, int) or window <= 0:
            raise ValueError("window must be a positive integer")
        if min_periods is None:
            min_periods = window
        if isinstance(min_periods, bool) or not isinstance(min_periods, int) or not 0 <= min_periods <= window:
            raise ValueError("min_periods must be between zero and window")
        self.window = window
        self.min_periods = min_periods
        self._index = -1
        self._window: deque[tuple[int, float]] = deque()
        self._maxima: deque[tuple[int, float]] = deque()
        self._nobs = 0

    def update(self, value: object) -> float:
        self._index += 1
        current = _as_float(value, finite_only=True)
        if current == current:
            self._nobs += 1
            while self._maxima and self._maxima[-1][1] <= current:
                self._maxima.pop()
            self._maxima.append((self._index, current))
        self._window.append((self._index, current))

        expired_before = self._index - self.window + 1
        while self._window and self._window[0][0] < expired_before:
            index, expired = self._window.popleft()
            if expired == expired:
                self._nobs -= 1
            if self._maxima and self._maxima[0][0] == index:
                self._maxima.popleft()

        if self._nobs < self.min_periods or not self._maxima:
            return math.nan
        return self._maxima[0][1]


class EWMMean:
    """Online equivalent of ``Series.ewm(span=..., adjust=False).mean()``."""

    def __init__(self, *, span: float) -> None:
        span = float(span)
        if not math.isfinite(span) or span < 1:
            raise ValueError("span must be finite and at least one")
        com = (span - 1.0) / 2.0
        effective_alpha = 1.0 / (1.0 + com)
        self._decay = 1.0 - effective_alpha
        self._new_weight = effective_alpha
        self._weighted = math.nan
        self._old_weight = 1.0
        self._started = False

    def update(self, value: object) -> float:
        current = _as_float(value, finite_only=True)
        observed = current == current
        if not self._started:
            self._started = True
            self._weighted = current
        elif self._weighted == self._weighted:
            self._old_weight *= self._decay
            if observed:
                if self._weighted != current:
                    self._weighted = self._old_weight * self._weighted + self._new_weight * current
                    self._weighted /= self._old_weight + self._new_weight
                self._old_weight = 1.0
        elif observed:
            self._weighted = current

        return self._weighted


class PctChange:
    """Incremental equivalent of ``Series.pct_change`` with pad filling."""

    def __init__(self, periods: int = 1) -> None:
        if isinstance(periods, bool) or not isinstance(periods, int) or periods <= 0:
            raise ValueError("periods must be a positive integer")
        self.periods = periods
        self._filled: deque[float] = deque(maxlen=periods)
        self._last_valid = math.nan

    def update(self, value: object) -> float:
        current = _as_float(value)
        if current == current:
            self._last_valid = current
        else:
            current = self._last_valid
        previous = self._filled[0] if len(self._filled) == self.periods else math.nan
        self._filled.append(current)
        if current != current or previous != previous:
            return math.nan
        if previous != 0.0:
            return current / previous - 1.0
        # Preserve IEEE 0/0 and signed-zero division without a per-bar error context.
        with np.errstate(divide="ignore", invalid="ignore"):
            return float(np.float64(current) / np.float64(previous) - 1.0)


__all__ = ["EWMMean", "PctChange", "RollingMax", "RollingMean"]
