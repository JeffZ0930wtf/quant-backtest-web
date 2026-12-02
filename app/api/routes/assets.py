"""标的检索：名称 / 拼音 / 首字母 / 代码。

前端输入框用它做联想，展示列用 ``/assets/resolve`` 把代码换成「中文名（代码）」。
"""

from __future__ import annotations

from fastapi import APIRouter, Query

from app.assets import catalog

router = APIRouter(tags=["assets"])


@router.get("/assets/search")
def search_assets(
    q: str = Query("", description="代码 / 中文名 / 全拼 / 首字母"),
    limit: int = Query(12, ge=1, le=50),
) -> dict[str, object]:
    items = catalog.search(q, limit=limit)
    return {"query": q, "count": len(items), "items": items}


@router.get("/assets/catalog")
def asset_catalog() -> dict[str, object]:
    """全量名称表。前端只用来把代码渲染成「中文名（代码）」，所以省掉拼音字段。"""
    items = [
        {
            "code": item["code"],
            "name": item["name"],
            "asset_type": item["asset_type"],
            "label": item["label"],
            "available": item["available"],
        }
        for item in catalog.all_assets()
    ]
    return {"count": len(items), "items": items}


@router.get("/assets/resolve")
def resolve_assets(codes: str = Query("", description="逗号分隔，支持 512100 / etf:512100.SH")) -> dict[str, object]:
    wanted = [part.strip() for part in codes.split(",") if part.strip()]
    return {"items": catalog.resolve(wanted)}
