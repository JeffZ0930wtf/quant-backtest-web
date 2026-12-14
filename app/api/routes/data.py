from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
import pyarrow.parquet as pq

from app.assets.catalog import load_catalog
from app.core.config import Settings
from app.core.paths import amv_series_dir
from app.data.availability import DataAvailabilityService
from app.data.coverage import DataCoverageService
from app.data.coverage_index import CoverageIndex
from app.data.inventory import scan_inventory
from app.data.maintenance import (
    MaintenanceOverlapError,
    MaintenanceRequest,
    acquire_maintenance_root,
    create_maintenance_task,
    release_maintenance_root,
    run_maintenance,
)
from app.data.providers.tushare_provider import TushareProvider
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.data.sync.runs import SyncRunStore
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
    inventory = scan_inventory(settings.paths.data_dir)
    coverage = DataCoverageService(store).stock_coverage(
        start_date=start_date,
        end_date=end_date,
        trade_date=trade_date,
        inventory=inventory,
    )
    daily_entries = [item for item in inventory.entries if item.asset_type == "stock" and item.kind == "daily"]
    basic_entries = [item for item in inventory.entries if item.asset_type == "stock" and item.kind == "daily_basic"]
    latest_daily = max((item.end_date for item in daily_entries if item.end_date), default=None)
    latest_basic = max((item.end_date for item in basic_entries if item.end_date), default=None)
    b1_panel = _b1_panel_summary(settings.paths.data_dir)
    if b1_panel.get("latest_date") and latest_daily and str(b1_panel["latest_date"]) < latest_daily:
        b1_panel["status"] = "stale"
    datasets = {
        "daily": _dataset_summary(daily_entries, latest_daily),
        "daily_basic": _dataset_summary(basic_entries, latest_basic),
        "amv": _amv_summary(settings.paths.data_dir),
        "b1_panel": b1_panel,
        "financials": _financials_summary(settings.paths.data_dir),
    }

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
        "datasets": datasets,
    }


def _dataset_summary(entries: list[object], latest_date: str | None) -> dict[str, object]:
    files = len(entries)
    return {
        "exists": files > 0,
        "status": "ready" if files and latest_date else "incomplete" if files else "missing",
        "latest_date": latest_date,
        "files": files,
    }


def _amv_summary(data_dir: Path) -> dict[str, object]:
    root = amv_series_dir(data_dir)
    values_path = root / "amv_partial.npy"
    calendar_path = root / "calendar.json"
    if not values_path.is_file() or not calendar_path.is_file():
        return {"exists": False, "status": "missing", "latest_date": None}
    try:
        import numpy as np

        dates = json.loads(calendar_path.read_text(encoding="utf-8"))
        count = int(np.load(values_path, mmap_mode="r").shape[0])
        if not isinstance(dates, list) or not dates or len(dates) != count:
            return {"exists": True, "status": "error", "latest_date": None, "error": "0AMV 日历与数值数量不一致"}
        return {"exists": True, "status": "ready", "latest_date": str(dates[-1]), "rows": count}
    except Exception as exc:
        return {"exists": True, "status": "error", "latest_date": None, "error": f"0AMV 状态读取失败：{type(exc).__name__}"}


def _b1_panel_summary(data_dir: Path) -> dict[str, object]:
    root = Path(data_dir) / "screen"
    panel = root / "b1_daily.parquet"
    metadata = root / "b1_daily.json"
    if not panel.is_file() or not metadata.is_file():
        return {"exists": False, "status": "missing", "latest_date": None}
    try:
        payload = json.loads(metadata.read_text(encoding="utf-8"))
        identity = payload.get("panel_identity", {}) if isinstance(payload, dict) else {}
        stat = panel.stat()
        matches = not identity or (identity.get("size") == stat.st_size and identity.get("mtime_ns") == stat.st_mtime_ns)
        latest = payload.get("coverage_end") or payload.get("last_date")
        return {
            "exists": True,
            "status": "ready" if matches and latest else "error" if not matches else "incomplete",
            "latest_date": latest or None,
            "generated_at": payload.get("generated_at"),
        }
    except Exception as exc:
        return {"exists": True, "status": "error", "latest_date": None, "error": f"B1 面板状态读取失败：{type(exc).__name__}"}


def _financials_summary(data_dir: Path) -> dict[str, object]:
    directory = Path(data_dir) / "stock" / "financials"
    try:
        paths = sorted(directory.glob("code=*/data.parquet")) if directory.is_dir() else []
    except OSError:
        paths = []
    latest: str | None = None
    latest_period: str | None = None
    date_basis = ""
    invalid_files = 0
    for path in paths:
        try:
            parquet = pq.ParquetFile(path)
            columns = set(parquet.schema.names)
            basis = next((name for name in ("ann_date", "f_ann_date", "report_date", "end_date", "trade_date") if name in columns), None)
            if basis:
                value = _parquet_latest_date(parquet, path, basis)
                if value and (latest is None or value > latest):
                    latest, date_basis = value, basis
            if "end_date" in columns:
                value = _parquet_latest_date(parquet, path, "end_date")
                if value and (latest_period is None or value > latest_period):
                    latest_period = value
        except Exception:
            invalid_files += 1
    status = "error" if invalid_files else "ready" if paths and latest else "incomplete" if paths else "missing"
    return {
        "exists": bool(paths),
        "status": status,
        "latest_date": latest,
        "latest_period": latest_period,
        "date_basis": date_basis,
        "files": len(paths),
        "error": f"{invalid_files} 个文件读取异常" if invalid_files else None,
    }


def _parquet_latest_date(parquet: object, path: Path, column: str) -> str | None:
    names = list(parquet.schema.names)
    index = names.index(column)
    values: list[str] = []
    for row_group in range(parquet.metadata.num_row_groups):
        stats = parquet.metadata.row_group(row_group).column(index).statistics
        if stats is None or stats.max is None:
            table = pq.read_table(path, columns=[column])
            values.extend(_date_text(value) for value in table.column(column).to_pylist())
            break
        values.append(_date_text(stats.max))
    return max((value for value in values if value), default=None)


def _date_text(value: object) -> str:
    if value is None:
        return ""
    if hasattr(value, "strftime"):
        return value.strftime("%Y%m%d")
    text = str(value).strip().replace("-", "").replace("/", "")
    if "." in text:
        text = text.split(".", 1)[0]
    return text if text.lower() not in {"nan", "none", "nat"} else ""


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
def ensure_scope(request: Request, scope: MarketScope) -> object:
    settings: Settings = request.app.state.settings
    store = getattr(request.app.state, "data_store", None) or MarketDataStore(settings.paths.data_dir)
    provider = _request_data_provider(request, settings)
    try:
        result = _run_legacy_maintenance(
            request,
            MaintenanceRequest(
                kind="ensure_scope",
                workflow="ensure_scope",
                scope=scope.model_dump(mode="json"),
            ),
            provider=provider,
            store=store,
        )
    except MaintenanceOverlapError as exc:
        raise HTTPException(status_code=409, detail="A data maintenance job is already active for this data root") from exc
    except Exception:
        return JSONResponse(status_code=400, content={"detail": "scope data preparation failed"})
    if result.legacy_payload is None or any(error["code"] != "range_not_covered" for error in result.errors):
        return JSONResponse(status_code=400, content={"detail": "scope data preparation failed"})
    legacy = result.legacy_payload or {}
    return {asset_key: item.model_dump(mode="json") for asset_key, item in legacy.items()}


@router.post("/sync/daily-basic-date")
def sync_daily_basic_date(request: Request, body: SyncDailyBasicDateRequest) -> object:
    try:
        settings: Settings = request.app.state.settings
        store = getattr(request.app.state, "data_store", None) or MarketDataStore(settings.paths.data_dir)
        provider = _request_data_provider(request, settings)
        maintenance = _run_legacy_maintenance(
            request,
            MaintenanceRequest(
                kind="daily",
                workflow="daily_basic_date",
                options={"trade_date": body.trade_date},
            ),
            provider=provider,
            store=store,
        )
        if maintenance.status != "success":
            return JSONResponse(status_code=400, content={"detail": "daily-basic date sync failed"})
        result = maintenance.legacy_payload
        return {
            "dataset": result.dataset,
            "rows": result.rows,
            "path": result.path.as_posix(),
        }
    except MaintenanceOverlapError:
        return JSONResponse(status_code=409, content={"detail": "A data maintenance job is already active for this data root"})
    except Exception:
        return JSONResponse(status_code=400, content={"detail": "daily-basic date sync failed"})


def _request_data_provider(request: Request, settings: Settings) -> object:
    provider = getattr(request.app.state, "data_provider", None)
    if provider is None:
        provider = getattr(request.app.state, "provider", None)
    return provider if provider is not None else TushareProvider(settings.tushare.token)


def _run_legacy_maintenance(
    request: Request,
    maintenance_request: MaintenanceRequest,
    *,
    provider: object,
    store: MarketDataStore,
):
    settings: Settings = request.app.state.settings
    lease = acquire_maintenance_root(store)
    try:
        handle = create_maintenance_task(
            settings,
            maintenance_request,
            service=request.app.state.task_service,
        )
        return run_maintenance(
            settings,
            maintenance_request,
            task=handle.context,
            provider=provider,
            store=store,
        )
    finally:
        release_maintenance_root(lease)


@router.get("/last-update")
def last_update(request: Request) -> dict[str, object]:
    """最近一次增量更新的结果（由 scripts/ingestion/daily_update.py 写入）。"""
    import json

    settings: Settings = request.app.state.settings
    path = settings.paths.result_dir / "last_update.json"
    if not path.exists():
        return {"available": False, "path": path.as_posix()}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # pragma: no cover - 坏文件
        return {"available": False, "path": path.as_posix(), "error": str(exc)}
    payload["available"] = True
    return payload

@router.post("/update-now")
def update_now(request: Request) -> object:
    """手动触发一次增量更新（同步执行，最长约 5 分钟）。"""
    from app.signals.scheduler import run_data_update_job

    settings: Settings = request.app.state.settings
    try:
        result = run_data_update_job(settings)
    except Exception as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    payload: dict[str, object] = dict(result)
    path = Path(__file__).resolve().parents[3] / "results" / "last_update.json"
    if path.exists():
        try:
            import json

            payload.update(json.loads(path.read_text(encoding="utf-8")))
        except Exception:  # pragma: no cover
            pass
    return payload
