from __future__ import annotations

import numpy as np
import pandas as pd

from app.screener.b1_rules import B1_DEFAULTS, compute_b1_rows, pct_in_closed_interval


def _oversold_frame(*, periods: int = 122) -> pd.DataFrame:
    """Build a mature uptrend ending in two small-volume down days."""
    rising_days = periods - 2
    dates = pd.bdate_range("2025-01-01", periods=periods).strftime("%Y%m%d")
    close = 10.0
    rows: list[dict[str, float | str]] = []
    for index in range(periods):
        if index < rising_days:
            if index % 5 == 4:
                close *= 0.998
                volume = 900.0
            else:
                close *= 1.0075
                volume = 2000.0
        else:
            close *= 0.98
            volume = 900.0
        rows.append(
            {
                "trade_date": dates[index],
                "open": close * 0.999,
                "high": close * 1.004,
                "low": close * 0.995,
                "close": close,
                "volume": volume,
            }
        )
    rows[-1]["volume"] = 300.0
    return pd.DataFrame(rows)


def test_b1_shared_defaults_use_the_approved_candidate_thresholds() -> None:
    assert B1_DEFAULTS == {
        "window": 20,
        "ratio": 1.5,
        "min_days": 3,
        "j_max": 13.0,
        "pct_min": -2.0,
        "pct_max": 2.0,
    }


def test_pct_filter_accepts_closed_bounds_with_only_roundoff_tolerance() -> None:
    assert pct_in_closed_interval((102.0 / 100.0 - 1.0) * 100.0)
    assert pct_in_closed_interval(-2.0)
    assert pct_in_closed_interval(2.0)
    assert not pct_in_closed_interval(2.000001)
    assert not pct_in_closed_interval(-2.000001)
    assert not pct_in_closed_interval(float("nan"))
    assert not pct_in_closed_interval(float("inf"))
    assert not pct_in_closed_interval(None)


def test_compute_b1_rows_uses_unrounded_volume_ratio_and_accepts_vol_alias() -> None:
    frame = _oversold_frame().rename(columns={"volume": "vol"})
    changes = frame["close"].pct_change()
    frame.loc[changes > 0, "vol"] = 1500.0
    frame.loc[changes < 0, "vol"] = 1000.0
    frame.loc[frame.index[-1], "vol"] = 1000.0

    exact = compute_b1_rows(frame)
    assert exact["trade_date"].iloc[-1] == frame["trade_date"].iloc[-1]
    assert exact["score"].iloc[-1] == 1.5

    frame.loc[changes > 0, "vol"] = 1500.0001
    above = compute_b1_rows(frame)
    assert above["trade_date"].iloc[-1] == frame["trade_date"].iloc[-1]

    frame.loc[changes > 0, "vol"] = 1499.9999
    displayed_as_boundary = compute_b1_rows(frame)
    assert displayed_as_boundary.empty


def test_compute_b1_rows_includes_minus_two_pct_endpoint_and_rejects_outside() -> None:
    frame = _oversold_frame()
    frame.loc[frame.index[-1], "close"] = frame.loc[frame.index[-2], "close"] * 0.98
    frame.loc[frame.index[-1], "open"] = frame.loc[frame.index[-1], "close"] * 0.999
    frame.loc[frame.index[-1], "high"] = frame.loc[frame.index[-1], "close"] * 1.004
    frame.loc[frame.index[-1], "low"] = frame.loc[frame.index[-1], "close"] * 0.995
    endpoint_rows = compute_b1_rows(frame)
    assert endpoint_rows["trade_date"].iloc[-1] == frame["trade_date"].iloc[-1]

    frame.loc[frame.index[-1], "close"] = frame.loc[frame.index[-2], "close"] * (1.0 - 0.02000001)
    frame.loc[frame.index[-1], "open"] = frame.loc[frame.index[-1], "close"] * 0.999
    frame.loc[frame.index[-1], "high"] = frame.loc[frame.index[-1], "close"] * 1.004
    frame.loc[frame.index[-1], "low"] = frame.loc[frame.index[-1], "close"] * 0.995
    outside_rows = compute_b1_rows(frame)
    assert frame["trade_date"].iloc[-1] not in set(outside_rows["trade_date"])


def test_compute_b1_rows_does_not_backfill_pre_maturity_signals_or_look_ahead() -> None:
    frame = _oversold_frame()
    mature_rows = compute_b1_rows(frame)
    assert mature_rows["trade_date"].min() >= frame["trade_date"].iloc[69]

    prefix = frame.iloc[:100].copy()
    prefix_rows = compute_b1_rows(prefix)
    full_prefix_rows = mature_rows.loc[mature_rows["trade_date"] <= prefix["trade_date"].iloc[-1]]
    pd.testing.assert_frame_equal(prefix_rows, full_prefix_rows.reset_index(drop=True))


def test_compute_b1_rows_rejects_missing_or_nonfinite_daily_percent() -> None:
    frame = _oversold_frame()
    frame.loc[frame.index[-2], "close"] = np.nan
    rows = compute_b1_rows(frame)
    assert frame["trade_date"].iloc[-1] not in set(rows["trade_date"])
