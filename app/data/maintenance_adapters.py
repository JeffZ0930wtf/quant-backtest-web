from __future__ import annotations

import json
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd

from app.core.config import Settings
from app.core.paths import amv_series_dir
from app.data.storage.parquet_store import MarketDataStore
from app.data.sync.full_market import (
    FullMarketDailyBasicSyncRequest,
    FullMarketDailySyncRequest,
    FullMarketSyncService,
)
from app.data.sync.market_data import sync_daily_basic_by_trade_date
from app.data.sync.scope_sync import ScopeSyncService
from app.market.scope import AssetType, Frequency, MarketScope
from app.screener.b1_panel import b1_panel_is_current, build_b1_panel

from .maintenance import MaintenanceRequest


DAILY_FIELDS = "ts_code,trade_date,open,high,low,close,pre_close,pct_chg,vol,amount"
BASIC_FIELDS = "ts_code,trade_date,turnover_rate,pe,pe_ttm,pb,ps,total_share,float_share,total_mv,circ_mv"
INDEX_FIELDS = "ts_code,trade_date,close,open,high,low,pre_close,change,pct_chg,vol,amount"
FUND_FIELDS = "ts_code,trade_date,open,high,low,close,pre_close,change,pct_chg,vol,amount"
HISTORY_DAILY_FIELDS = "ts_code,trade_date,open,high,low,close,pre_close,change,pct_chg,vol,amount"
DAILY_BASIC_HISTORY_FIELDS = (
    "ts_code,trade_date,close,turnover_rate,turnover_rate_f,volume_ratio,"
    "pe,pe_ttm,pb,ps,ps_ttm,dv_ratio,dv_ttm,"
    "total_share,float_share,free_share,total_mv,circ_mv"
)
LAMBDA = 12.0 / 13.0


@dataclass(frozen=True)
class MaintenanceOutcome:
    counts: dict[str, Any]
    stages: list[dict[str, Any]]
    errors: list[dict[str, str]]
    warnings: list[str]
    sync_ids: list[str]
    outputs: list[str]
    legacy_payload: Any


class _RateGate:
    def __init__(self, rate: float) -> None:
        self.interval = 1.0 / rate if rate > 0 else 0.0
        self.next_at = 0.0
        self.lock = threading.Lock()

    def wait(self) -> None:
        if self.interval <= 0:
            return
        with self.lock:
            now = time.time()
            delay = self.next_at - now
            if delay > 0:
                time.sleep(delay)
            self.next_at = max(now, self.next_at) + self.interval


def execute_maintenance(
    *,
    settings: Settings,
    request: MaintenanceRequest,
    provider: object,
    store: MarketDataStore,
    progress: Callable[[int, int | None, str], None],
) -> MaintenanceOutcome:
    if request.workflow == "daily_update":
        return _daily_update(settings, request, provider, store, progress)
    if request.workflow == "daily_basic_date":
        return _daily_basic_date(request, provider, store)
    if request.workflow == "stock_history":
        return _stock_history(request, provider, store, progress)
    if request.workflow == "stock_daily_basic_history":
        return _stock_daily_basic_history(request, provider, store, progress)
    if request.workflow == "full_market":
        return _full_market(request, provider, store, progress)
    if request.workflow == "ensure_scope":
        return _ensure_scope(request, provider, store, progress)
    raise ValueError("unsupported maintenance workflow")


def _query(provider: object, api: str, *, gate: _RateGate | None = None, **params: object) -> pd.DataFrame:
    client = provider
    query = getattr(client, "query", None)
    if not callable(query):
        client_factory = getattr(provider, "_client", None)
        if not callable(client_factory):
            raise TypeError("provider does not support raw query")
        client = client_factory()
        query = getattr(client, "query", None)
    if not callable(query):
        raise TypeError("provider does not support raw query")
    active_gate = gate or _RateGate(0)
    last_error: ValueError | None = None
    for attempt in range(5):
        active_gate.wait()
        try:
            frame = query(api, **params)
            if frame is None:
                return pd.DataFrame()
            return frame
        except ValueError as exc:
            last_error = exc
            if "频率" in str(exc) and attempt < 4:
                time.sleep(3 * (attempt + 1))
                continue
            raise
    if last_error is not None:
        raise ValueError("provider request failed") from last_error
    return pd.DataFrame()


def _daily_basic_date(
    request: MaintenanceRequest,
    provider: object,
    store: MarketDataStore,
) -> MaintenanceOutcome:
    result = sync_daily_basic_by_trade_date(
        provider,
        store,
        trade_date=request.options["trade_date"],
    )
    counts = _counts("trade_date", 1, 1, 1, 0, 0, 0, result.rows)
    stages = [_stage("daily_basic_date", "trade_date", 1, 1, 1, 0, 0, 0, result.rows)]
    return MaintenanceOutcome(
        counts=counts,
        stages=stages,
        errors=[],
        warnings=[],
        sync_ids=[],
        outputs=["stock/daily_basic"],
        legacy_payload=result,
    )


def _stock_history(
    request: MaintenanceRequest,
    provider: object,
    store: MarketDataStore,
    progress: Callable[[int, int | None, str], None],
) -> MaintenanceOutcome:
    options = request.options
    data_path = store.base_dir / "universe" / "stock_basic.parquet"
    if not data_path.exists():
        raise FileNotFoundError("stock universe is missing")
    universe = pd.read_parquet(data_path)
    codes = list(options["codes"]) if options["codes"] else universe["ts_code"].astype(str).tolist()
    if options["only_missing"]:
        codes = [code for code in codes if not store.has_daily_bars("stock", code)]
    if options["limit"]:
        codes = codes[: options["limit"]]

    started = time.time()
    ok = empty = failed = rows = 0
    failure_lines: list[str] = []
    errors: list[dict[str, str]] = []
    gate = _RateGate(float(options["rate"]))
    with ThreadPoolExecutor(max_workers=options["workers"]) as pool:
        futures = {
            pool.submit(
                _sync_stock_history_one,
                provider,
                store,
                code,
                start=options["start"],
                end=options["end"],
                overwrite=options["overwrite"],
                gate=gate,
            ): code
            for code in codes
        }
        for index, future in enumerate(as_completed(futures), start=1):
            code, row_count, status, error_code = future.result()
            if status == "ok":
                ok += 1
                rows += row_count
            elif status == "empty":
                empty += 1
            else:
                failed += 1
                failure_lines.append(f"{code} error: {error_code}")
                errors.append(_safe_item_error(code, error_code))
            progress(index, len(codes), "stock history")

    failure_path = store.base_dir / "universe" / "sync_failures.txt"
    if failure_lines:
        failure_path.write_text("\n".join(failure_lines), encoding="utf-8")
    elapsed = round(time.time() - started, 1)
    counts = _counts("asset", len(codes), len(codes), ok, 0, empty, failed, rows)
    stages = [_stage("stock_history", "asset", len(codes), len(codes), ok, 0, empty, failed, rows)]
    legacy = {
        "ok": ok,
        "empty": empty,
        "failed": failed,
        "rows": rows,
        "failures": failure_lines,
        "elapsed_sec": elapsed,
        "requested": len(codes),
        "failure_file": failure_path if failure_lines else None,
    }
    outputs = ["universe/sync_failures.txt"] if failure_lines else []
    if ok > 0 or failed == 0:
        panel_stage, panel_errors, panel_outputs = _refresh_b1_panel(store, progress)
        stages.append(panel_stage)
        errors.extend(panel_errors)
        outputs.extend(panel_outputs)
    return MaintenanceOutcome(counts, stages, errors, [], [], outputs, legacy)


def _refresh_b1_panel(
    store: MarketDataStore,
    progress: Callable[[int, int | None, str], None],
) -> tuple[dict[str, Any], list[dict[str, str]], list[str]]:
    stage = {
        "name": "b1_panel",
        "unit": "stage",
        "requested": 1,
        "completed": 0,
        "success": 0,
        "skipped": 0,
        "failed": 0,
        "rows": 0,
    }
    try:
        if b1_panel_is_current(store.base_dir, adjust="qfq"):
            stage.update(completed=1, skipped=1)
            return stage, [], []

        panel = build_b1_panel(
            store.base_dir,
            adjust="qfq",
            progress=lambda done, total: progress(done, total, "B1 candidate panel"),
        )
    except Exception as exc:
        stage.update(completed=1, failed=1)
        errors = [{
            "item": "b1_panel",
            "code": _safe_error_code(type(exc).__name__),
            "message": "B1 candidate panel refresh failed",
        }]
        return stage, errors, []

    stage.update(completed=1, success=1, rows=int(len(panel)))
    return stage, [], ["screen/b1_daily.parquet", "screen/b1_daily.json"]


def _sync_stock_history_one(
    provider: object,
    store: MarketDataStore,
    code: str,
    *,
    start: str | None,
    end: str | None,
    overwrite: bool,
    gate: _RateGate,
) -> tuple[str, int, str, str | None]:
    try:
        daily = _query(
            provider, "daily", gate=gate, ts_code=code, start_date=start, end_date=end,
            fields=HISTORY_DAILY_FIELDS,
        )
        if daily.empty:
            return code, 0, "empty", None
        adj = _query(provider, "adj_factor", gate=gate, ts_code=code, start_date=start, end_date=end)
        if not adj.empty:
            daily = daily.merge(adj[["trade_date", "adj_factor"]], on="trade_date", how="left")
        else:
            daily["adj_factor"] = 1.0
        daily["adj_factor"] = pd.to_numeric(daily["adj_factor"], errors="coerce").fillna(1.0)
        daily = daily.drop_duplicates(subset=["trade_date"])
        store.write_daily_bars(daily, asset_type="stock", code=code, overwrite=overwrite)
        return code, len(daily), "ok", None
    except (ValueError, OSError) as exc:
        return code, 0, "error", type(exc).__name__


def _stock_daily_basic_history(
    request: MaintenanceRequest,
    provider: object,
    store: MarketDataStore,
    progress: Callable[[int, int | None, str], None],
) -> MaintenanceOutcome:
    options = request.options
    data_path = store.base_dir / "universe" / "stock_basic.parquet"
    if not data_path.exists():
        raise FileNotFoundError("stock universe is missing")
    universe = pd.read_parquet(data_path)
    codes = list(options["codes"]) if options["codes"] else universe["ts_code"].astype(str).tolist()
    if options["only_missing"]:
        codes = [code for code in codes if not store.has_daily_basic(code)]
    if options["limit"]:
        codes = codes[: options["limit"]]

    started = time.time()
    ok = empty = failed = rows = 0
    failure_lines: list[str] = []
    errors: list[dict[str, str]] = []
    gate = _RateGate(float(options["rate"]))
    with ThreadPoolExecutor(max_workers=options["workers"]) as pool:
        futures = {
            pool.submit(
                _sync_daily_basic_history_one,
                provider,
                store,
                code,
                start=options["start"],
                end=options["end"],
                gate=gate,
            ): code
            for code in codes
        }
        for index, future in enumerate(as_completed(futures), start=1):
            code, row_count, status, error_code = future.result()
            if status == "ok":
                ok += 1
                rows += row_count
            elif status == "empty":
                empty += 1
            else:
                failed += 1
                failure_lines.append(f"{code} error: {error_code}")
                errors.append(_safe_item_error(code, error_code))
            progress(index, len(codes), "daily basic history")

    failure_path = store.base_dir / "universe" / "daily_basic_failures.txt"
    if failure_lines:
        failure_path.write_text("\n".join(failure_lines), encoding="utf-8")
    elapsed = round(time.time() - started, 1)
    counts = _counts("asset", len(codes), len(codes), ok, 0, empty, failed, rows)
    stages = [_stage("daily_basic_history", "asset", len(codes), len(codes), ok, 0, empty, failed, rows)]
    legacy = {
        "ok": ok,
        "empty": empty,
        "failed": failed,
        "rows": rows,
        "failures": failure_lines,
        "elapsed_sec": elapsed,
        "requested": len(codes),
        "failure_file": failure_path if failure_lines else None,
    }
    outputs = ["universe/daily_basic_failures.txt"] if failure_lines else []
    return MaintenanceOutcome(counts, stages, errors, [], [], outputs, legacy)


def _sync_daily_basic_history_one(
    provider: object,
    store: MarketDataStore,
    code: str,
    *,
    start: str | None,
    end: str | None,
    gate: _RateGate,
) -> tuple[str, int, str, str | None]:
    try:
        frame = _query(
            provider,
            "daily_basic",
            gate=gate,
            ts_code=code,
            start_date=start,
            end_date=end,
            fields=DAILY_BASIC_HISTORY_FIELDS,
        )
        if frame.empty:
            return code, 0, "empty", None
        frame = frame.drop_duplicates(subset=["trade_date"]).sort_values("trade_date")
        frame["trade_date"] = frame["trade_date"].astype(str)
        store.write_daily_basic(frame, code=code, overwrite=True)
        return code, len(frame), "ok", None
    except (ValueError, OSError) as exc:
        return code, 0, "error", type(exc).__name__


def _daily_update(
    settings: Settings,
    request: MaintenanceRequest,
    provider: object,
    store: MarketDataStore,
    progress: Callable[[int, int | None, str], None],
) -> MaintenanceOutcome:
    options = request.options
    result_dir = Path(settings.paths.result_dir).expanduser()
    if not result_dir.is_absolute():
        result_dir = Path(settings.project_root).expanduser() / result_dir
    amv_dir = amv_series_dir(store.base_dir)
    started_clock = time.time()
    started_text = time.strftime("%Y-%m-%dT%H:%M:%S")
    payload: dict[str, Any] = {"started_at": started_text}
    days = [] if options["skip_bars"] else _missing_days(provider, store, options["date"])
    updated_days: list[str] = []
    processed = 0
    successful = 0
    skipped = 0
    failed_dates = 0
    total_rows = 0
    stock_stage = {"name": "stock_daily", "unit": "trade_date", "requested": len(days), "completed": 0, "success": 0, "skipped": 0, "failed": 0, "rows": 0}
    basic_stage = {"name": "daily_basic", "unit": "trade_date", "requested": len(days), "completed": 0, "success": 0, "skipped": 0, "failed": 0, "rows": 0}
    index_stage = {"name": "index", "unit": "asset", "requested": 0, "completed": 0, "success": 0, "skipped": 0, "failed": 0, "rows": 0}
    etf_stage = {"name": "etf", "unit": "asset", "requested": 0, "completed": 0, "success": 0, "skipped": 0, "failed": 0, "rows": 0}
    errors: list[dict[str, str]] = []
    prerequisite_failed = False

    for index, day in enumerate(days, start=1):
        stock_result = None
        index_result = None
        etf_result = None
        current_stage = "stock_daily"
        accounted = False
        try:
            if _has_day(store, "stock", "600519.SH", day):
                stock_result = {"rows": 0, "files": 0, "skipped": True}
            else:
                stock_result = _update_stocks(provider, store, day)
                if not stock_result.get("rows"):
                    payload.setdefault("skipped_days", []).append(day)
                    skipped += 1
                    processed += 1
                    stock_stage["completed"] = processed
                    stock_stage["skipped"] += 1
                    break
            current_stage = "index"
            index_result = _update_index(provider, store, day)
            current_stage = "etf"
            etf_result = _update_etf(provider, store, day)
            payload.setdefault("stocks", []).append({"day": day, **stock_result})
            payload.setdefault("index", []).append({"day": day, **index_result})
            payload.setdefault("etf", []).append({"day": day, **etf_result})
            if stock_result.get("skipped"):
                skipped += 1
                stock_stage["skipped"] += 1
            else:
                updated_days.append(day)
                successful += 1
                stock_stage["success"] += 1
                basic_stage["success"] += 1
            processed += 1
            stock_stage["completed"] = processed
            basic_stage["completed"] = processed
            stock_stage["rows"] += int(stock_result.get("rows", 0))
            basic_stage["rows"] += int(stock_result.get("basic_rows", 0))
            index_stage["requested"] += int(index_result.get("codes", 0))
            index_stage["completed"] += int(index_result.get("codes", 0))
            index_stage["success"] += int(index_result.get("files", 0))
            etf_stage["requested"] += int(etf_result.get("codes", 0))
            etf_stage["completed"] += int(etf_result.get("codes", 0))
            etf_stage["success"] += int(etf_result.get("files", 0))
            total_rows += int(stock_result.get("rows", 0)) + int(stock_result.get("basic_rows", 0))
            accounted = True
            current_stage = "progress"
            progress(processed, len(days), "daily update")
        except Exception as exc:
            errors.append(_safe_item_error(current_stage, type(exc).__name__))
            if current_stage != "progress":
                prerequisite_failed = True
                failed_dates += 1
            if not accounted:
                if stock_result is not None:
                    payload.setdefault("stocks", []).append({"day": day, **stock_result})
                    if stock_result.get("skipped"):
                        stock_stage["skipped"] += 1
                    else:
                        updated_days.append(day)
                        stock_stage["success"] += 1
                        basic_stage["success"] += 1
                        stock_stage["rows"] += int(stock_result.get("rows", 0))
                        basic_stage["rows"] += int(stock_result.get("basic_rows", 0))
                        total_rows += int(stock_result.get("rows", 0)) + int(stock_result.get("basic_rows", 0))
                if index_result is not None:
                    payload.setdefault("index", []).append({"day": day, **index_result})
                    index_stage["requested"] += int(index_result.get("codes", 0))
                    index_stage["completed"] += int(index_result.get("codes", 0))
                    index_stage["success"] += int(index_result.get("files", 0))
                if etf_result is not None:
                    payload.setdefault("etf", []).append({"day": day, **etf_result})
                    etf_stage["requested"] += int(etf_result.get("codes", 0))
                    etf_stage["completed"] += int(etf_result.get("codes", 0))
                    etf_stage["success"] += int(etf_result.get("files", 0))
            if not accounted:
                if current_stage == "stock_daily":
                    stock_stage["failed"] += 1
                    basic_stage["failed"] += 1
                elif current_stage == "index":
                    index_stage["requested"] += 1
                    index_stage["completed"] += 1
                    index_stage["failed"] += 1
                else:
                    etf_stage["requested"] += 1
                    etf_stage["completed"] += 1
                    etf_stage["failed"] += 1
            if not accounted:
                processed += 1
            stock_stage["completed"] = processed
            basic_stage["completed"] = processed
            if current_stage != "progress":
                try:
                    progress(processed, len(days), "daily update")
                except Exception as progress_exc:
                    errors.append(_safe_item_error("progress", type(progress_exc).__name__))
            break

    b1_stage = None
    b1_outputs: list[str] = []
    if not options["skip_bars"] and stock_stage["failed"] == 0:
        from app.market.input_providers.calendar_index import refresh_calendar_index

        try:
            payload["calendar_index"] = refresh_calendar_index(store.base_dir)
        except Exception as exc:
            errors.append(_safe_item_error("calendar_index", type(exc).__name__))
        b1_stage, b1_errors, b1_outputs = _refresh_b1_panel(store, progress)
        errors.extend(b1_errors)

    reference_stage = None
    if (not prerequisite_failed and not options["skip_bars"]
            and (store.base_dir / "universe/pit/catalog.json").is_file()):
        from app.data.reference_sync import sync_references

        gate = _RateGate(3)
        progress(0, 1, "更新上市退市、ST 变更、历史标的池与估值")
        try:
            today = pd.Timestamp.now(tz="Asia/Shanghai").strftime("%Y%m%d")
            count = sync_references(store.base_dir, lambda api, **kw: _query(provider, api, gate=gate, **kw), today)
            metadata = json.loads((store.base_dir / "universe/pit/catalog.json").read_text(encoding="utf-8"))
            payload["references"] = {"sources": count, "stock_facts": metadata["stock_facts"]}
        except Exception as exc:
            count = 0
            errors.append(_safe_item_error("references", type(exc).__name__))
            payload["references"] = {"status": "failed", "reason": type(exc).__name__}
        reference_stage = dict(name="references", unit="stage", requested=1, completed=1,
                               success=int(bool(count)), skipped=0, failed=int(not count), rows=count)
        progress(1, 1, "标的池与估值已更新" if count else "标的池更新失败，保留上次版本")

    payload["days_updated"] = updated_days
    payload["elapsed_sec"] = round(time.time() - started_clock, 1)
    payload["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    result_path = result_dir / "last_update.json"
    amv_failed = False
    last_update_written = False
    if not prerequisite_failed:
        try:
            payload["amv"] = _update_amv(store, amv_dir)
        except Exception as exc:
            amv_failed = True
            errors.append(_safe_item_error("amv", type(exc).__name__))
            payload["amv"] = {"status": "failed", "reason": "AMV refresh failed"}
        else:
            _atomic_write(result_path, payload)
            last_update_written = True

    requested = len(days)
    completed = processed
    counts = _counts(
        "trade_date", requested, completed, successful, skipped, 0,
        failed_dates, total_rows,
    )
    stages = [stock_stage, basic_stage, index_stage, etf_stage]
    if b1_stage is not None:
        stages.append(b1_stage)
    amv_stage = {
        "name": "amv", "unit": "stage", "requested": 1,
        "completed": 0 if prerequisite_failed else 1,
        "success": 0 if prerequisite_failed or amv_failed else 1,
        "skipped": 1 if prerequisite_failed else 0,
        "failed": 1 if amv_failed else 0,
        "rows": 0,
    }
    if reference_stage is not None:
        stages.append(reference_stage)
    stages.append(amv_stage)
    return MaintenanceOutcome(
        counts=counts,
        stages=stages,
        errors=errors,
        warnings=[],
        sync_ids=[],
        outputs=(
            ["last_update.json", "series/amv/amv_partial.npy", "series/amv/calendar.json"]
            if last_update_written else []
        ) + b1_outputs + (["universe/stock_basic.parquet", "universe/namechange.parquet",
                            "universe/pit/catalog.json"] if reference_stage and reference_stage["success"] else []),
        legacy_payload=payload,
    )


def _missing_days(provider: object, store: MarketDataStore, explicit: str | None) -> list[str]:
    today = pd.Timestamp.now(tz="Asia/Shanghai").strftime("%Y%m%d")
    if explicit:
        begin = explicit
    else:
        path = store.daily_bars_path("stock", "600519.SH")
        data = pd.read_parquet(path, columns=["trade_date"])
        last_day = pd.Timestamp(data["trade_date"].astype(str).max())
        begin = (last_day + pd.Timedelta(days=1)).strftime("%Y%m%d")
    calendar = _query(provider, "trade_cal", exchange="SSE", start_date=begin, end_date=today)
    if calendar is None or calendar.empty:
        return []
    opens = sorted(calendar[calendar["is_open"].astype(int) == 1]["cal_date"].astype(str))
    return [day for day in opens if day <= today]


def _has_day(store: MarketDataStore, asset_type: str, code: str, day: str) -> bool:
    path = store.daily_bars_path(asset_type, code)
    if not path.exists():
        return False
    try:
        data = pd.read_parquet(path, columns=["trade_date"])
    except Exception:
        return False
    return bool((data["trade_date"].astype(str) == day).any())


def _legacy_store_daily(store: MarketDataStore, asset_type: str, code: str, row: dict[str, Any]) -> None:
    path = store.daily_bars_path(asset_type, code)
    data = pd.DataFrame([row])
    if path.exists():
        old = pd.read_parquet(path)
        data = data[[column for column in data.columns if column in old.columns]]
    store.write_daily_bars(data, asset_type=asset_type, code=code)


def _update_stocks(provider: object, store: MarketDataStore, day: str) -> dict[str, Any]:
    daily = _query(provider, "daily", trade_date=day, fields=DAILY_FIELDS)
    if daily.empty:
        return {"rows": 0, "files": 0, "note": "tushare 该日无股票日线（非交易日或尚未发布）"}
    adj = _query(provider, "adj_factor", trade_date=day, fields="ts_code,trade_date,adj_factor")
    basic = _query(provider, "daily_basic", trade_date=day, fields=BASIC_FIELDS)
    daily = daily.merge(adj[["ts_code", "adj_factor"]], on="ts_code", how="left")
    daily["trade_date"] = daily["trade_date"].astype(str)
    basic["trade_date"] = basic["trade_date"].astype(str)

    def save_bar(row: dict[str, Any]) -> None:
        code = row["ts_code"]
        _legacy_store_daily(store, "stock", code, {
            "ts_code": code, "trade_date": day, "open": _fnum(row.get("open")),
            "high": _fnum(row.get("high")), "low": _fnum(row.get("low")), "close": _fnum(row.get("close")),
            "volume": _fnum(row.get("vol")), "amount": _fnum(row.get("amount")),
            "adj_factor": _fnum(row.get("adj_factor"), 1.0),
        })

    rows = daily.to_dict("records")
    with ThreadPoolExecutor(max_workers=12) as pool:
        list(pool.map(save_bar, rows))

    def save_basic(row: dict[str, Any]) -> None:
        code = row["ts_code"]
        new = {
            key: (float(row[key]) if key not in ("ts_code", "trade_date") and pd.notna(row.get(key)) else row.get(key))
            for key in BASIC_FIELDS.split(",")
        }
        new["trade_date"] = day
        store.write_daily_basic(pd.DataFrame([new]), code=code)

    with ThreadPoolExecutor(max_workers=12) as pool:
        list(pool.map(save_basic, basic.to_dict("records")))
    return {"rows": len(daily), "files": len(daily), "basic_rows": len(basic)}


def _fnum(value: Any, default: float = float("nan")) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if np.isfinite(number) else default


def _update_index(provider: object, store: MarketDataStore, day: str) -> dict[str, int]:
    base = store.base_dir / "index" / "daily"
    codes = sorted(path.name.split("=", 1)[1] for path in base.glob("code=*")) if base.exists() else []
    done = 0
    for code in codes:
        if _has_day(store, "index", code, day):
            continue
        frame = _query(provider, "index_daily", ts_code=code, start_date=day, end_date=day, fields=INDEX_FIELDS)
        if frame.empty:
            continue
        row = frame.iloc[0].to_dict()
        close = _fnum(row.get("close"))
        if not np.isfinite(close):
            continue
        _legacy_store_daily(store, "index", code, {
            "ts_code": code, "trade_date": day,
            "open": _fnum(row.get("open"), close), "high": _fnum(row.get("high"), close),
            "low": _fnum(row.get("low"), close), "close": close,
            "volume": _fnum(row.get("vol"), 0.0), "amount": _fnum(row.get("amount"), 0.0),
            "adj_factor": 1.0,
        })
        done += 1
    return {"files": done, "codes": len(codes)}


def _update_etf(provider: object, store: MarketDataStore, day: str) -> dict[str, int]:
    base = store.base_dir / "etf" / "daily"
    codes = sorted(path.name.split("=", 1)[1] for path in base.glob("code=*")) if base.exists() else []
    done = 0
    for code in codes:
        if _has_day(store, "etf", code, day):
            continue
        frame = _query(provider, "fund_daily", ts_code=code, start_date=day, end_date=day, fields=FUND_FIELDS)
        if frame.empty:
            continue
        adj = _query(provider, "fund_adj", ts_code=code, start_date=day, end_date=day, fields="ts_code,trade_date,adj_factor")
        factor = _fnum(adj.iloc[0]["adj_factor"], 1.0) if not adj.empty else 1.0
        row = frame.iloc[0].to_dict()
        close = _fnum(row.get("close"))
        if not np.isfinite(close):
            continue
        _legacy_store_daily(store, "etf", code, {
            "ts_code": code, "trade_date": day,
            "open": _fnum(row.get("open"), close), "high": _fnum(row.get("high"), close),
            "low": _fnum(row.get("low"), close), "close": close,
            "volume": _fnum(row.get("vol"), 0.0), "amount": _fnum(row.get("amount"), 0.0),
            "adj_factor": factor,
        })
        done += 1
    return {"files": done, "codes": len(codes)}


def amv_sums(store: MarketDataStore, days: int | None = None) -> pd.Series:
    acc: dict[str, float] = {}
    base = store.base_dir / "stock" / "daily"
    code_dirs = sorted(base.glob("code=*")) if base.exists() else []
    for child in code_dirs:
        code = child.name.split("=", 1)[1]
        try:
            daily = pd.read_parquet(store.daily_bars_path("stock", code), columns=["trade_date", "close"])
            basic = pd.read_parquet(store.daily_basic_path(code), columns=["trade_date", "turnover_rate", "float_share"])
        except Exception:
            continue
        merged = daily.merge(basic, on="trade_date", how="inner").dropna(subset=["close", "turnover_rate", "float_share"])
        merged = merged[merged["float_share"] > 0]
        if len(merged) < 5:
            continue
        if days:
            merged = merged.tail(days)
        q = np.clip(merged["turnover_rate"].to_numpy(dtype=float) / 100.0, 0.0, 1.0)
        f = np.empty_like(q)
        previous = q[0]
        bcoef = LAMBDA * (1.0 - q)
        for index in range(1, len(q)):
            previous = q[index] + bcoef[index] * previous
            f[index] = previous
        values = merged["close"].to_numpy(dtype=float) * merged["float_share"].to_numpy(dtype=float) * 1e4 * f
        for day, value in zip(merged["trade_date"].astype(str).to_numpy(), values):
            acc[day] = acc.get(day, 0.0) + float(value)
    return pd.Series(acc).sort_index()


def _update_amv(store: MarketDataStore, amv_dir: Path) -> dict[str, Any]:
    calendar_path = amv_dir / "calendar.json"
    array_path = amv_dir / "amv_partial.npy"
    calendar = [day.replace("-", "") for day in json.loads(calendar_path.read_text(encoding="utf-8"))]
    old = pd.Series(np.load(array_path), index=pd.to_datetime(calendar))
    splice = old.index[-1].strftime("%Y%m%d")
    sums = amv_sums(store)
    if splice not in sums.index:
        return {"status": "skip", "reason": f"S 序列里没有拼接日 {splice}"}
    scale = float(old.iloc[-1]) / float(sums[splice])
    new_days = [day for day in sums.index if day > splice and np.isfinite(sums[day]) and float(sums[day]) > 0]
    if not new_days:
        return {"status": "up-to-date", "splice": splice, "amv_last": float(old.iloc[-1])}
    added = {day: scale * float(sums[day]) for day in new_days}
    extended = pd.concat([
        old,
        pd.Series([added[day] for day in new_days], index=pd.to_datetime(new_days)),
    ]).sort_index()
    np.save(array_path, extended.to_numpy(dtype=float))
    calendar_path.write_text(
        json.dumps([day.strftime("%Y-%m-%d") for day in extended.index]), encoding="utf-8"
    )
    last = extended.index[-1]
    previous = extended.iloc[-2]
    pct = (extended.iloc[-1] / previous - 1.0) * 100
    return {
        "status": "appended",
        "days": new_days,
        "scale": round(scale, 6),
        "amv_last": float(extended.iloc[-1]),
        "amv_date": last.strftime("%Y%m%d"),
        "amv_pct": round(float(pct), 2),
    }


def _full_market(
    request: MaintenanceRequest,
    provider: object,
    store: MarketDataStore,
    progress: Callable[[int, int | None, str], None],
) -> MaintenanceOutcome:
    options = request.options
    if options["dataset"] == "daily":
        full_request = FullMarketDailySyncRequest(
            start_date=options["start_date"],
            end_date=options["end_date"],
            skip_existing=options["skip_existing"],
            coverage_mode=options["coverage_mode"],
            continue_on_error=options["continue_on_error"],
            sleep_seconds=options["sleep_seconds"],
        )
        result = FullMarketSyncService(provider, store, progress_callback=progress).sync_daily(full_request)
    else:
        full_request = FullMarketDailyBasicSyncRequest(
            start_date=options["start_date"],
            end_date=options["end_date"],
            skip_existing=options["skip_existing"],
            coverage_mode=options["coverage_mode"],
            continue_on_error=options["continue_on_error"],
            sleep_seconds=options["sleep_seconds"],
        )
        result = FullMarketSyncService(provider, store, progress_callback=progress).sync_daily_basic(full_request)
    errors = [
        {
            "item": str(item.get("target", "trade_date")),
            "code": _safe_error_code(item.get("error_type", "sync_error")),
            "message": "full-market trade date failed",
        }
        for item in result.errors
    ]
    counts = _counts(
        "trade_date",
        result.requested_count,
        result.success_count + result.skipped_count + result.empty_count + result.failed_count,
        result.success_count,
        result.skipped_count,
        result.empty_count,
        result.failed_count,
        result.row_count,
    )
    stages = [_stage(
        "full_market",
        "trade_date",
        result.requested_count,
        counts["completed"],
        result.success_count,
        result.skipped_count,
        result.empty_count,
        result.failed_count,
        result.row_count,
    )]
    output = f"sync_runs/{result.sync_id}.json"
    outputs = [output]
    if options["dataset"] == "daily" and (result.success_count > 0 or result.failed_count == 0):
        panel_stage, panel_errors, panel_outputs = _refresh_b1_panel(store, progress)
        stages.append(panel_stage)
        errors.extend(panel_errors)
        outputs.extend(panel_outputs)
    return MaintenanceOutcome(
        counts,
        stages,
        errors,
        [],
        [result.sync_id],
        outputs,
        result,
    )


def _ensure_scope(
    request: MaintenanceRequest,
    provider: object,
    store: MarketDataStore,
    progress: Callable[[int, int | None, str], None],
) -> MaintenanceOutcome:
    scope = MarketScope.model_validate(request.scope)
    results: dict[str, Any] = {}
    errors: list[dict[str, str]] = []
    success = skipped = failed = rows = completed = 0
    total = len(scope.assets)
    stock_scope_covered = False
    for index, asset in enumerate(scope.assets, start=1):
        single_scope = scope.model_copy(update={"assets": [asset]})
        try:
            item = ScopeSyncService(provider=provider, store=store).ensure(single_scope)
            results.update(item)
            asset_result = item.get(asset.key)
            if asset_result is not None:
                rows += asset_result.sync_result.rows if asset_result.sync_result is not None else 0
                if asset_result.after.covers_requested_range:
                    if asset.asset_type == AssetType.STOCK:
                        stock_scope_covered = True
                    if asset_result.synced:
                        success += 1
                    else:
                        skipped += 1
                else:
                    failed += 1
                    errors.append({
                        "item": asset.code,
                        "code": "range_not_covered",
                        "message": "requested data range remains incomplete",
                    })
        except Exception as exc:
            failed += 1
            errors.append(_safe_item_error(asset.code, type(exc).__name__))
            completed += 1
            progress(completed, total, "ensure scope")
            break
        completed += 1
        progress(completed, total, "ensure scope")
    counts = _counts("asset", total, completed, success, skipped, 0, failed, rows)
    stages = [_stage("ensure_scope", "asset", total, completed, success, skipped, 0, failed, rows)]
    outputs: list[str] = []
    if scope.frequency == Frequency.DAILY and stock_scope_covered:
        panel_stage, panel_errors, panel_outputs = _refresh_b1_panel(store, progress)
        stages.append(panel_stage)
        errors.extend(panel_errors)
        outputs.extend(panel_outputs)
    return MaintenanceOutcome(counts, stages, errors, [], [], outputs, results)


def _counts(
    unit: str,
    requested: int | None,
    completed: int,
    success: int,
    skipped: int,
    empty: int,
    failed: int,
    rows: int,
) -> dict[str, Any]:
    return {
        "unit": unit,
        "requested": requested,
        "completed": completed,
        "success": success,
        "skipped": skipped,
        "empty": empty,
        "failed": failed,
        "rows": rows,
    }


def _stage(
    name: str,
    unit: str,
    requested: int | None,
    completed: int,
    success: int,
    skipped: int,
    empty: int,
    failed: int,
    rows: int,
) -> dict[str, Any]:
    return {
        "name": name,
        "unit": unit,
        "requested": requested,
        "completed": completed,
        "success": success,
        "skipped": skipped,
        "empty": empty,
        "failed": failed,
        "rows": rows,
    }


def _safe_item_error(item: str, error_code: str) -> dict[str, str]:
    return {
        "item": item,
        "code": _safe_error_code(error_code),
        "message": "provider or write step failed",
    }


def _safe_error_code(value: Any) -> str:
    text = "".join(char if char.isalnum() or char in "_.-" else "_" for char in str(value))
    return text[:64] or "sync_error"


def _write_failure_lines(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def _atomic_write(path: Path, payload: dict[str, Any]) -> None:
    from app.data.maintenance import _atomic_json

    _atomic_json(path, payload)
