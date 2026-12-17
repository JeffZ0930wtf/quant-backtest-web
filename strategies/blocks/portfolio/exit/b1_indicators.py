"""B1 按持仓增量维护指标。清仓后由策略释放该标的的缓存。"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from app.backtest.indicators import EWMMean, PctChange, RollingMax, RollingMean
from app.market.scope import AssetRef


class PositionIndicatorState:
    """Incremental numeric indicators for one currently held asset."""

    def __init__(self) -> None:
        self.last_date: str | None = None
        self.previous_row: dict[str, Any] | None = None
        self.latest_row: dict[str, Any] | None = None
        self.close_ma5 = RollingMean(5, min_periods=5)
        self.close_ma10 = RollingMean(10, min_periods=10)
        self.close_ma20 = RollingMean(20, min_periods=20)
        self.close_ma60 = RollingMean(60, min_periods=60)
        self.close_ewm_first = EWMMean(span=10)
        self.close_ewm_second = EWMMean(span=10)
        self.volume_ma5 = RollingMean(5, min_periods=5)
        self.volume_ma20 = RollingMean(20, min_periods=20)
        self.high_max60 = RollingMax(60, min_periods=60)
        self.close_pct = PctChange()

    def advance(self, history: pd.DataFrame) -> None:
        if history is None or history.empty:
            return
        columns = ("open", "high", "low", "close", "volume")
        values: dict[str, np.ndarray] = {}
        for name in columns:
            if name in history.columns:
                values[name] = pd.to_numeric(history[name], errors="coerce").to_numpy(dtype=float, na_value=np.nan)
            else:
                values[name] = np.full(len(history), np.nan, dtype=float)
        dates = history["trade_date"].astype(str).to_numpy()
        rows = zip(
            dates,
            values["open"],
            values["high"],
            values["low"],
            values["close"],
            values["volume"],
        )
        for trade_date, open_value, high_value, low_value, close, volume in rows:
            trade_date = str(trade_date)
            if not trade_date or (self.last_date is not None and trade_date <= self.last_date):
                continue
            high = high_value
            ma5 = self.close_ma5.update(close)
            ma10 = self.close_ma10.update(close)
            ma20 = self.close_ma20.update(close)
            ma60 = self.close_ma60.update(close)
            ewm_first = self.close_ewm_first.update(close)
            white = self.close_ewm_second.update(ewm_first)
            volume_ma5 = self.volume_ma5.update(volume)
            volume_ma20 = self.volume_ma20.update(volume)
            high60 = self.high_max60.update(high)
            pct = self.close_pct.update(close) * 100.0
            row = {
                "trade_date": trade_date,
                "open": _number(open_value),
                "high": _number(high),
                "low": _number(low_value),
                "close": _number(close),
                "volume": _number(volume),
                "ma5": ma5,
                "yellow": (ma5 + ma10 + ma20 + ma60) / 4.0,
                "white": white,
                "volume_ma5": volume_ma5,
                "volume_ma20": volume_ma20,
                "high60": high60,
                "pct": pct,
            }
            self.previous_row = self.latest_row
            self.latest_row = row
            self.last_date = trade_date


def position_row(ctx: Any, asset: AssetRef, indicators: dict) -> tuple[PositionIndicatorState, dict | None]:
    key = asset.key
    state = indicators.get(key)
    if state is not None and state.last_date is not None and ctx.trade_date < state.last_date:
        state = None
        indicators.pop(key, None)
    after = state.last_date if state is not None else None
    history = ctx.history(asset, after=after)
    if state is None:
        if history.empty:
            return PositionIndicatorState(), None
        state = PositionIndicatorState()
        indicators[key] = state
    state.advance(history)
    latest = state.latest_row
    if latest is None or str(latest["trade_date"]) != ctx.trade_date:
        return state, None
    return state, latest


def _number(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None
