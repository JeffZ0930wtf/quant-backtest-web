from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.assets.catalog import load_catalog
from app.core.config import Settings
from app.data.availability import DataAvailabilityService
from app.data.coverage import DataCoverageService
from app.data.coverage_index import CoverageIndex
from app.data.providers.tushare_provider import TushareProvider
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.data.sync.market_data import sync_daily_basic_by_trade_date
from app.data.sync.runs import SyncRunStore
from app.data.sync.scope_sync import ScopeSyncService
from app.market.history import MarketHistoryService
from app.market.scope import AssetType, MarketScope


router = APIRouter(prefix="/data", tags=["data"])


class SyncDailyBasicDateRequest(BaseModel):
    trade_date: str


@router.get("/status")
def data_status(
    request: Request,
    start_date: str | None = None,
    end_date: str | None = None,
    trade_date: str | None = None,
) -> dict[str, object]:
    settings: Settings = request.app.state.settings
    store = MarketDataStore(settings.paths.data_dir)
    coverage = DataCoverageService(store).stock_coverage(
        start_date=start_date,
        end_date=end_date,
        trade_date=trade_date,
    )

    return {
        "data_dir": settings.paths.data_dir.as_posix(),
        "stock_basic": coverage.stock_basic_exists,
        "trade_calendar_sse": coverage.trade_calendar_exists,
        "stock_basic_count": coverage.stock_basic_count,
        "expected_count": coverage.expected_count,
        "daily_file_count": coverage.daily_file_count,
        "daily_basic_file_count": coverage.daily_basic_file_count,
        "daily_range_ready_count": coverage.daily_range_ready_count,
        "daily_basic_range_ready_count": coverage.daily_basic_range_ready_count,
        "daily_exact_date_ready_count": coverage.daily_exact_date_ready_count,
        "daily_basic_exact_date_ready_count": coverage.daily_basic_exact_date_ready_count,
        "daily_ready_ratio": coverage.daily_ready_ratio,
        "daily_basic_ready_ratio": coverage.daily_basic_ready_ratio,
        "daily_health": coverage.daily_health,
        "daily_basic_health": coverage.daily_basic_health,
        "start_date": coverage.start_date,
        "end_date": coverage.end_date,
        "trade_date": coverage.trade_date,
        "warnings": coverage.warnings,
    }


@router.get("/sync-runs")
def sync_runs(request: Request, limit: int = 20) -> list[dict[str, object]]:
    settings: Settings = request.app.state.settings
    return [record.to_dict() for record in SyncRunStore(settings.paths.data_dir).list(limit=limit)]


@router.get("/coverage")
def data_coverage(
    request: Request,
    asset_type: str = "stock",
    q: str = "",
    limit: int = 200,
    offset: int = 0,
    order: str = "code",
    descending: bool = False,
    refresh: bool = False,
) -> dict[str, object]:
    """已入库标的的起止区间清单（按 parquet 元数据扫描，带磁盘缓存）。"""

    settings: Settings = request.app.state.settings
    data_dir = settings.paths.data_dir
    kind = (asset_type or "stock").strip().lower()
    if kind not in ("stock", "etf", "index"):
        return JSONResponse(
            status_code=400,
            content={"detail": f"不支持的资产类型 {asset_type}（可用：stock / etf / index）"},
        )

    index = CoverageIndex(data_dir)
    payload = index.load(refresh=refresh)
    page = index.query(
        payload,
        asset_type=kind,
        keyword=q,
        limit=max(1, min(int(limit or 200), 2000)),
        offset=max(0, int(offset or 0)),
        order=order,
        descending=descending,
    )

    names: dict[str, str] = {}
    if any(not row.get("name") for row in page["rows"]):
        try:
            for code, meta in load_catalog(data_dir).items():
                names[code] = meta.name
        except Exception:  # 名称表缺失不影响区间展示
            names = {}
        for row in page["rows"]:
            if not row.get("name"):
                row["name"] = names.get(row["code"], "")

    return {
        "asset_type": kind,
        "generated_at": payload.get("generated_at"),
        "summary": index.summary(payload, kind),
        **page,
    }


@router.get("/history/{asset_type}/{code}")
def history(
    request: Request,
    asset_type: AssetType,
    code: str,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[dict[str, object]]:
    settings: Settings = request.app.state.settings
    store = MarketDataStore(settings.paths.data_dir)
    data = DuckDBMarketData(store).history(
        asset_type=asset_type,
        code=code,
        start_date=start_date,
        end_date=end_date,
    )
    return data.to_dict("records")


@router.post("/history/query")
def history_query(request: Request, scope: MarketScope) -> dict[str, list[dict[str, object]]]:
    settings: Settings = request.app.state.settings
    store = MarketDataStore(settings.paths.data_dir)
    service = MarketHistoryService(DuckDBMarketData(store))

    result = service.query(scope)
    return {asset_key: data.to_dict("records") for asset_key, data in result.items()}


@router.post("/availability")
def availability(request: Request, scope: MarketScope) -> dict[str, dict[str, object]]:
    settings: Settings = request.app.state.settings
    store = MarketDataStore(settings.paths.data_dir)
    service = DataAvailabilityService(DuckDBMarketData(store))

    result = service.check(scope)
    return {asset_key: item.model_dump(mode="json") for asset_key, item in result.items()}


@router.post("/ensure-scope")
def ensure_scope(request: Request, scope: MarketScope) -> dict[str, dict[str, object]]:
    settings: Settings = request.app.state.settings
    store = MarketDataStore(settings.paths.data_dir)
    provider = TushareProvider(settings.tushare.token)
    service = ScopeSyncService(provider=provider, store=store)

    result = service.ensure(scope)
    return {asset_key: item.model_dump(mode="json") for asset_key, item in result.items()}


@router.post("/sync/daily-basic-date")
def sync_daily_basic_date(request: Request, body: SyncDailyBasicDateRequest) -> object:
    try:
        settings: Settings = request.app.state.settings
        store = MarketDataStore(settings.paths.data_dir)
        provider = TushareProvider(settings.tushare.token)
        result = sync_daily_basic_by_trade_date(provider, store, trade_date=body.trade_date)
        return {
            "dataset": result.dataset,
            "rows": result.rows,
            "path": result.path.as_posix(),
        }
    except Exception as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
