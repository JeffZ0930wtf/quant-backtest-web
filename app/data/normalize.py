from __future__ import annotations

import pandas as pd


def normalize_daily_bars(data: pd.DataFrame) -> pd.DataFrame:
    normalized = data.copy()
    if "pct_change" in normalized.columns and "pct_chg" not in normalized.columns:
        normalized = normalized.rename(columns={"pct_change": "pct_chg"})
    if "vol" in normalized.columns and "volume" not in normalized.columns:
        normalized = normalized.rename(columns={"vol": "volume"})
    if "trade_date" in normalized.columns:
        normalized["trade_date"] = normalized["trade_date"].astype(str)
    if "volume" in normalized.columns:
        normalized["volume"] = pd.to_numeric(normalized["volume"], errors="coerce") * 10000
    if "amount" in normalized.columns:
        normalized["amount"] = pd.to_numeric(normalized["amount"], errors="coerce") * 1000
    return normalized


def normalize_daily_basic(data: pd.DataFrame) -> pd.DataFrame:
    normalized = data.copy()
    if "trade_date" in normalized.columns:
        normalized["trade_date"] = normalized["trade_date"].astype(str)

    for field in ("total_mv", "circ_mv"):
        if field in normalized.columns:
            normalized[field] = pd.to_numeric(normalized[field], errors="coerce") * 10000

    for field in ("total_share", "float_share", "free_share"):
        if field in normalized.columns:
            normalized[field] = pd.to_numeric(normalized[field], errors="coerce") * 10000

    return normalized


def normalize_stock_basic(data: pd.DataFrame) -> pd.DataFrame:
    normalized = data.copy()
    for field in ("list_date", "delist_date"):
        if field in normalized.columns:
            normalized[field] = normalized[field].map(_date_text_or_none)
    return normalized


def _date_text_or_none(value: object) -> str | None:
    if pd.isna(value):
        return None
    return str(value)
