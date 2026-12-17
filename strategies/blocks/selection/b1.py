"""筛选和排序只产生候选，持仓是否离场由主策略决定。"""

import math
from typing import Any

import numpy as np
import pandas as pd

from app.market.scope import AssetRef, AssetType
from app.screener.b1_rules import pct_in_closed_interval
from strategies.blocks._settings import Controls


def b1_candidates(ctx, direction, params, members=None) -> list[dict[str, Any]]:
    """Return eligible B1 candidates in the original stable score order."""
    pool = direction.on_date(ctx.trade_date)
    if pool == set() or (members is not None and not members):
        return []
    selection = ctx.selection("b1")
    ranked = sorted(
        ((str(row["code"]), float(row.get("score", 0.0))) for row in selection if row.get("code")
         and (members is None or "stock:" + str(row["code"]) in members)
         and direction.allows(row["code"], pool)),
        key=lambda item: (-item[1], item[0]),
    )
    candidates: list[dict[str, Any]] = []
    keys = [AssetRef(asset_type=AssetType.STOCK, code=code).key for code, _ in ranked]
    histories = ctx.histories(keys, bars=2)
    for key, (code, score) in zip(keys, ranked):
        frame = histories[key]
        if frame.empty or str(frame.iloc[-1]["trade_date"]) != ctx.trade_date:
            continue
        close_values = pd.to_numeric(frame["close"], errors="coerce") if "close" in frame else pd.Series(dtype=float)
        volume_values = pd.to_numeric(frame["volume"], errors="coerce") if "volume" in frame else pd.Series(dtype=float)
        price = _screen_value(close_values.iloc[-1]) if len(close_values) else None
        volume = _screen_value(volume_values.iloc[-1]) if len(volume_values) else None
        if price is None or price <= 0 or volume is None or volume <= 0:
            continue
        pct = _candidate_pct(ctx, key, price, close_values)
        if not pct_in_closed_interval(pct, lower=-2.0, upper=2.0):
            continue
        if params["exclude_st"]:
            status = ctx.feature("st_status", key)
            if status and bool(status.get("is_st")):
                continue
        if params["mv_min"] > 0 or params["mv_max"] < 1e9:
            market_value = ctx.feature("circ_mv", key)
            if market_value is None or str(market_value.get("trade_date")) != ctx.trade_date:
                continue
            value = _screen_value(market_value.get("circ_mv_yi"))
            if value is None or value < float(params["mv_min"]) or value > float(params["mv_max"]):
                continue
        candidates.append({"asset": key, "code": code, "score": score})
    return candidates


def _candidate_pct(ctx: Any, asset: str, current: float, close_values: pd.Series) -> float:
    """Read two bars normally; search the prefix only if the prior bar is null."""
    previous = close_values.iloc[-2] if len(close_values) >= 2 else np.nan
    if pd.isna(previous):
        prefix = ctx.history(asset)
        if prefix.empty or "close" not in prefix:
            return float("nan")
        earlier = pd.to_numeric(prefix["close"], errors="coerce").iloc[:-1].dropna()
        if earlier.empty:
            return float("nan")
        previous = earlier.iloc[-1]
    with np.errstate(divide="ignore", invalid="ignore"):
        return float((np.float64(current) / np.float64(previous) - 1.0) * 100.0)


def _screen_value(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


B1_FILTER = Controls(
    defaults={
        "exclude_st": True,
        "mv_min": 0.0,
        "mv_max": 1e9,
    },
    fields={
        "exclude_st": {"label": "排除 ST", "group": "候选过滤", "type": "boolean", "description": "候选股票为 ST 时跳过。"},
        "mv_min": {"label": "流通市值下限", "unit": "亿元", "group": "候选过滤", "type": "money_yi", "min": 0, "step": 1, "description": "0 表示不设下限。"},
        "mv_max": {"label": "流通市值上限", "unit": "亿元", "group": "候选过滤", "type": "money_yi", "min": 0, "step": 1, "blank_value": 1000000000.0, "description": "留空表示无上限。"},
    },
)
