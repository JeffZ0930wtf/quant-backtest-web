"""0AMV 活跃市值序列（供行情页副图使用）。"""

from __future__ import annotations

from typing import Any, Dict, Optional

import pandas as pd
from fastapi import APIRouter, HTTPException, Query

from app.strategy.amv import load_amv_series, resolve_amv_path

router = APIRouter(prefix="/amv", tags=["amv"])

_CACHE: Dict[str, Any] = {"mtime": None, "series": None}


def _series() -> pd.Series:
    path = resolve_amv_path(None)
    mtime = path.stat().st_mtime
    if _CACHE["series"] is None or _CACHE["mtime"] != mtime:
        _CACHE["series"] = load_amv_series()
        _CACHE["mtime"] = mtime
    return _CACHE["series"]


def _parse_day(value: Optional[str]) -> Optional[pd.Timestamp]:
    if not value:
        return None
    text = str(value).replace("-", "").strip()
    if len(text) != 8 or not text.isdigit():
        return None
    try:
        return pd.to_datetime(text, format="%Y%m%d")
    except (ValueError, TypeError):
        return None


@router.get("/series")
def amv_series(
    start: Optional[str] = Query(default=None, description="YYYYMMDD，省略表示最早"),
    end: Optional[str] = Query(default=None, description="YYYYMMDD，省略表示最新"),
    ma: int = Query(default=10, ge=2, le=250, description="均线窗口"),
) -> Dict[str, Any]:
    series = _series()
    begin = _parse_day(start)
    finish = _parse_day(end)
    if start and begin is None:
        raise HTTPException(status_code=400, detail="start 日期格式应为 YYYYMMDD")
    if end and finish is None:
        raise HTTPException(status_code=400, detail="end 日期格式应为 YYYYMMDD")
    sliced = series
    if begin is not None:
        sliced = sliced[sliced.index >= begin]
    if finish is not None:
        sliced = sliced[sliced.index <= finish]
    if sliced.empty:
        return {
            "points": [],
            "count": 0,
            "ma": ma,
            "start": start,
            "end": end,
            "warnings": ["所选区间没有 0AMV 数据（数据覆盖 2014-04 起）"],
        }

    ma_line = series.rolling(ma, min_periods=1).mean().reindex(sliced.index)
    pct = series.pct_change() * 100.0
    pct = pct.reindex(sliced.index)

    points = []
    for day, value in sliced.items():
        ma_value = ma_line.get(day)
        pct_value = pct.get(day)
        points.append(
            {
                "trade_date": day.strftime("%Y%m%d"),
                "value": round(float(value), 2),
                "ma": None if pd.isna(ma_value) else round(float(ma_value), 2),
                "pct": None if pd.isna(pct_value) else round(float(pct_value), 4),
            }
        )
    last = points[-1]
    return {
        "points": points,
        "count": len(points),
        "ma": ma,
        "start": points[0]["trade_date"],
        "end": points[-1]["trade_date"],
        "last": last,
        "warnings": [],
    }
