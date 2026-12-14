from __future__ import annotations

from datetime import date, datetime
from math import isfinite
from numbers import Integral, Real
from typing import Any

import numpy as np
import pandas as pd

from app.backtest.data import _validated_daily_date_token, normalize_daily_date


def _normalize_daily_date_before(value: Any) -> str:
    """Reference the pre-fast-path implementation for per-input equivalence."""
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
        return _normalize_daily_date_before(int(number))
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


class _StringSubclass(str):
    pass


def _outcome(function, value: Any) -> tuple[Any, ...]:
    try:
        return ("value", function(value))
    except Exception as exc:
        chain = []
        cause = exc
        while cause is not None:
            chain.append((type(cause), str(cause)))
            cause = cause.__cause__
        return ("error", type(exc), str(exc), tuple(chain))


def test_normalize_daily_date_fastpath_matches_previous_behavior_per_value() -> None:
    values = [
        "20240229",
        "20000229",
        "19000229",
        "20241301",
        "20240230",
        "00010101",
        "99991231",
        "12345678",
        "２０２６０１０２",
        "٢٠٢٦٠١٠٢",
        " 20240229 ",
        "",
        "   ",
        "\t20240229\n",
        "2024-02-29",
        "2024/02/29",
        "2024-02-29T00:00:00",
        "2024-02-29 00:00:00",
        "2024-02-29T09:30:00",
        "20240229T000000",
        _StringSubclass("20240229"),
        20240229,
        20240230,
        202402290,
        20240229.0,
        20240229.5,
        float("nan"),
        float("inf"),
        True,
        False,
        None,
        pd.NaT,
        pd.NA,
        np.datetime64("2024-02-29"),
        pd.Timestamp("2024-02-29"),
        pd.Timestamp("2024-02-29 09:30:00"),
        datetime(2024, 2, 29),
        datetime(2024, 2, 29, 9, 30),
        date(2024, 2, 29),
        [],
    ]

    for value in values:
        assert _outcome(normalize_daily_date, value) == _outcome(_normalize_daily_date_before, value), repr(value)
