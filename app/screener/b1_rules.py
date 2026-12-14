"""Shared, side-effect-free rules for the named B1 candidate pool."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd


B1_DEFAULTS: dict[str, Any] = {
    "window": 20,
    "ratio": 1.5,
    "min_days": 3,
    "j_max": 13.0,
    "pct_min": -2.0,
    "pct_max": 2.0,
}

_PCT_ROUNDOFF_TOLERANCE = 1e-10


def pct_in_closed_interval(
    pct: float | None,
    lower: float = -2.0,
    upper: float = 2.0,
) -> bool:
    """Return whether a finite daily percentage is inside an inclusive range.

    The tiny tolerance handles only floating point roundoff at computed endpoints.
    It is expressed in percentage points, so ``2.000001`` remains outside.
    """
    try:
        value = float(pct)
        low = float(lower)
        high = float(upper)
    except (TypeError, ValueError):
        return False
    return bool(
        np.isfinite(value)
        and np.isfinite(low)
        and np.isfinite(high)
        and value >= low - _PCT_ROUNDOFF_TOLERANCE
        and value <= high + _PCT_ROUNDOFF_TOLERANCE
    )


def _volume_column(frame: pd.DataFrame) -> str:
    for name in ("volume", "vol"):
        if name in frame.columns:
            return name
    raise ValueError("行情数据缺少 volume / vol 列")


def compute_b1_rows(
    frame: pd.DataFrame,
    *,
    window: int = B1_DEFAULTS["window"],
    ratio: float = B1_DEFAULTS["ratio"],
    min_days: int = B1_DEFAULTS["min_days"],
    j_max: float = B1_DEFAULTS["j_max"],
    pct_min: float = B1_DEFAULTS["pct_min"],
    pct_max: float = B1_DEFAULTS["pct_max"],
) -> pd.DataFrame:
    """Return this stock's B1 signal rows as ``trade_date, score``.

    The input is a date-ascending price view for one asset. Every indicator uses
    only the current bar and its prefix; the first eligible candidate is the
    seventieth valid close observation, independent of any future rows.
    """
    if frame is None or frame.empty:
        return pd.DataFrame(columns=["trade_date", "score"])
    data = frame if "trade_date" in frame.columns else frame.reset_index()
    if "trade_date" not in data.columns:
        raise ValueError("行情数据缺少 trade_date 列")
    dates = data["trade_date"].astype(str).str.replace("-", "", regex=False)
    close = pd.to_numeric(data["close"], errors="coerce")
    volume = pd.to_numeric(data[_volume_column(data)], errors="coerce")

    ma5 = close.rolling(5, min_periods=5).mean()
    ma10 = close.rolling(10, min_periods=10).mean()
    ma20 = close.rolling(20, min_periods=20).mean()
    ma60 = close.rolling(60, min_periods=60).mean()
    bull = (ma5 + ma10 + ma20 + ma60) / 4.0
    trend = close.ewm(span=10, adjust=False).mean().ewm(span=10, adjust=False).mean()
    vol_ma5 = volume.rolling(5, min_periods=5).mean()

    pct = close.pct_change(fill_method=None) * 100.0
    up = volume.where(pct > 0)
    down = volume.where(pct < 0)
    up_mean = up.rolling(window, min_periods=1).mean()
    down_mean = down.rolling(window, min_periods=1).mean()
    up_days = up.notna().rolling(window, min_periods=1).sum()
    down_days = down.notna().rolling(window, min_periods=1).sum()
    score = up_mean / down_mean.replace(0.0, np.nan)

    if "low" in data.columns and "high" in data.columns:
        low = pd.to_numeric(data["low"], errors="coerce")
        high = pd.to_numeric(data["high"], errors="coerce")
        lowest = low.rolling(9, min_periods=9).min()
        highest = high.rolling(9, min_periods=9).max()
        span = (highest - lowest).replace(0.0, np.nan)
        rsv = (close - lowest) / span * 100.0
        k_line = rsv.ewm(alpha=1.0 / 3.0, adjust=False).mean()
        d_line = k_line.ewm(alpha=1.0 / 3.0, adjust=False).mean()
        j_value = 3.0 * k_line - 2.0 * d_line
    else:
        j_value = pd.Series(np.nan, index=close.index)

    pct_ok = pct.notna() & np.isfinite(pct) & pct.ge(float(pct_min) - _PCT_ROUNDOFF_TOLERANCE) & pct.le(
        float(pct_max) + _PCT_ROUNDOFF_TOLERANCE
    )
    mature = close.notna().cumsum() >= 70
    hit = (
        mature
        & pct_ok
        & (volume <= vol_ma5)
        & (trend > bull)
        & (close > bull)
        & (up_days >= int(min_days))
        & (down_days >= int(min_days))
        & (score >= float(ratio))
        & (j_value < float(j_max))
        & bull.notna()
        & vol_ma5.notna()
        & volume.notna()
        & (volume > 0)
    )
    out = pd.DataFrame({"trade_date": dates.loc[hit].to_numpy(), "score": score.loc[hit].to_numpy()})
    out["score"] = pd.to_numeric(out["score"], errors="coerce").round(6)
    return out.dropna(subset=["score"]).reset_index(drop=True)


__all__ = ["B1_DEFAULTS", "compute_b1_rows", "pct_in_closed_interval"]
