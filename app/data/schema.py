from __future__ import annotations

import pandas as pd


def validate_daily(data: pd.DataFrame) -> pd.DataFrame:
    _require_columns(data, "daily", ["ts_code", "trade_date", "open", "high", "low", "close", "volume", "amount"])
    _require_non_null(data, "daily", "ts_code")
    _require_non_null(data, "daily", "trade_date")
    _require_positive(data, "daily", "close")
    return data


def validate_daily_basic(data: pd.DataFrame) -> pd.DataFrame:
    _require_columns(data, "daily_basic", ["ts_code", "trade_date"])
    _require_non_null(data, "daily_basic", "ts_code")
    _require_non_null(data, "daily_basic", "trade_date")
    for field in ("total_mv", "circ_mv", "total_share", "float_share", "free_share"):
        if field in data.columns:
            _require_non_negative_or_null(data, "daily_basic", field)
    return data


def validate_stock_basic(data: pd.DataFrame) -> pd.DataFrame:
    _require_columns(data, "stock_basic", ["ts_code"])
    _require_non_null(data, "stock_basic", "ts_code")
    return data


def _require_columns(data: pd.DataFrame, dataset: str, columns: list[str]) -> None:
    missing = [column for column in columns if column not in data.columns]
    if missing:
        msg = f"{dataset} must include {', '.join(missing)}"
        raise ValueError(msg)


def _require_non_null(data: pd.DataFrame, dataset: str, field: str) -> None:
    if data[field].isna().any():
        msg = f"{dataset}.{field} must not be null"
        raise ValueError(msg)


def _require_positive(data: pd.DataFrame, dataset: str, field: str) -> None:
    values = pd.to_numeric(data[field], errors="coerce")
    if values.isna().any() or (values <= 0).any():
        msg = f"{dataset}.{field} must be greater than 0"
        raise ValueError(msg)


def _require_non_negative_or_null(data: pd.DataFrame, dataset: str, field: str) -> None:
    values = pd.to_numeric(data[field], errors="coerce")
    if (values.dropna() < 0).any():
        msg = f"{dataset}.{field} must be non-negative"
        raise ValueError(msg)
