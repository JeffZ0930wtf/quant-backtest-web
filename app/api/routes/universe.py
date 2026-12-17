"""PIT 股票池（时点名单）接口。

``GET /universe/as-of`` 回答的问题是：**某一天，A 股真实可选的池子有哪些票**。
它按上市/退市窗口（+ 可选 ST、停牌）还原，而不是拿今天的列表去套历史。
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request

from app.universe.pit import PitUniverse, normalize_date

router = APIRouter(tags=["universe"])


def _universe_for(request: Request) -> PitUniverse:
    settings = request.app.state.settings
    return PitUniverse.from_dir(settings.paths.data_dir)


@router.get("/universe/as-of")
async def universe_as_of(
    request: Request,
    trade_date: str = Query(..., alias="date", description="交易日，YYYYMMDD 或 YYYY-MM-DD"),
    exclude_st: bool = Query(True, description="剔除当时处于 ST/*ST 的股票"),
    exclude_suspended: bool = Query(True, description="剔除当天停牌的股票"),
    local_only: bool = Query(False, description="只保留本地已有日线数据的股票"),
    limit: int = Query(0, ge=0, le=6000, description="只返回前 N 个代码，0 表示全部"),
) -> dict[str, object]:
    day = normalize_date(trade_date)
    if len(day) != 8:
        raise HTTPException(status_code=400, detail="日期格式应为 YYYYMMDD 或 YYYY-MM-DD")
    universe = _universe_for(request)
    snapshot = universe.codes_as_of(
        day,
        exclude_st=exclude_st,
        exclude_suspended=exclude_suspended,
        local_only=local_only,
    )
    payload = snapshot.to_dict(limit=limit or None)
    payload["filter"] = {
        "exclude_st": exclude_st,
        "exclude_suspended": exclude_suspended,
        "local_only": local_only,
    }
    return payload


@router.get("/universe/status")
async def universe_status(request: Request) -> dict[str, object]:
    universe = _universe_for(request)
    coverage = universe.coverage()
    settings = request.app.state.settings
    data_dir = settings.paths.data_dir
    manifest = Path(data_dir) / "universe/pit/catalog.json"
    if manifest.is_file():
        facts = json.loads(manifest.read_text(encoding="utf-8")).get("stock_facts")
        if facts:
            coverage["stock_facts"] = {key: value for key, value in facts.items() if key != "sha256"}

    daily_root = Path(data_dir) / "stock" / "daily"
    local_count = len([p for p in daily_root.glob("code=*")]) if daily_root.exists() else 0
    coverage.update(
        {
            "local_daily_codes": local_count,
            "data_dir": str(data_dir),
            "ready": bool(coverage.get("has_basic")),
            "next_step": ""
            if coverage.get("has_basic")
            else "先跑 python -m scripts.ingestion.sync_universes",
        }
    )
    return coverage
