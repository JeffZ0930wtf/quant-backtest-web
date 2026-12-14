from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.data.calendar import TradingCalendarService
from app.data.manifest import DataManifestService
from app.data.normalize import normalize_daily_bars, normalize_daily_basic
from app.data.schema import validate_daily, validate_daily_basic
from app.data.storage.parquet_store import MarketDataStore
from app.data.sync.runs import SyncRunRecord, SyncRunStatus, SyncRunStore


@dataclass(frozen=True)
class FullMarketDailySyncRequest:
    start_date: str
    end_date: str
    skip_existing: bool = True
    coverage_mode: str = "range"
    continue_on_error: bool = True
    sleep_seconds: float = 0.2


@dataclass(frozen=True)
class FullMarketDailyBasicSyncRequest:
    start_date: str
    end_date: str
    skip_existing: bool = True
    coverage_mode: str = "range"
    continue_on_error: bool = True
    sleep_seconds: float = 0.2


@dataclass(frozen=True)
class FullMarketSyncResult:
    dataset: str
    start_date: str
    end_date: str
    requested_count: int
    row_count: int
    success_count: int
    skipped_count: int
    empty_count: int
    failed_count: int
    errors: list[dict[str, str]]
    warnings: list[str]
    sync_id: str

    def to_dict(self) -> dict[str, object]:
        return {
            "dataset": self.dataset,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "requested_count": self.requested_count,
            "row_count": self.row_count,
            "success_count": self.success_count,
            "skipped_count": self.skipped_count,
            "empty_count": self.empty_count,
            "failed_count": self.failed_count,
            "errors": self.errors,
            "warnings": self.warnings,
            "sync_id": self.sync_id,
        }


class FullMarketSyncService:
    def __init__(
        self,
        provider: object,
        store: MarketDataStore,
        *,
        progress_callback: Any | None = None,
    ) -> None:
        self.provider = provider
        self.store = store
        self.calendar = TradingCalendarService(store)
        self.manifest = DataManifestService(store)
        self.run_store = SyncRunStore(store.base_dir)
        self.progress_callback = progress_callback

    def sync_daily(self, request: FullMarketDailySyncRequest) -> FullMarketSyncResult:
        return self._sync(
            dataset="stock.daily",
            request=request,
            fetch=lambda trade_date: self.provider.fetch_daily_by_trade_date(trade_date=trade_date),
            normalize_validate=lambda data: validate_daily(normalize_daily_bars(data)),
            write=lambda data: self.store.bulk_upsert_daily_bars(data),
            manifest_dataset="daily",
        )

    def sync_daily_basic(self, request: FullMarketDailyBasicSyncRequest) -> FullMarketSyncResult:
        return self._sync(
            dataset="stock.daily_basic",
            request=request,
            fetch=lambda trade_date: self.provider.fetch_daily_basic_by_trade_date(trade_date=trade_date),
            normalize_validate=lambda data: validate_daily_basic(normalize_daily_basic(data)),
            write=lambda data: self.store.bulk_upsert_daily_basic(data),
            manifest_dataset="daily_basic",
        )

    def dry_run_daily(self, request: FullMarketDailySyncRequest) -> dict[str, object]:
        return self._dry_run(dataset="stock.daily", request=request)

    def dry_run_daily_basic(self, request: FullMarketDailyBasicSyncRequest) -> dict[str, object]:
        return self._dry_run(dataset="stock.daily_basic", request=request)

    def _dry_run(
        self,
        *,
        dataset: str,
        request: FullMarketDailySyncRequest | FullMarketDailyBasicSyncRequest,
    ) -> dict[str, object]:
        self._validate_request(request)
        trade_day_count = len(self.calendar.trade_dates(request.start_date, request.end_date))
        max_expected_rows = trade_day_count * 6000
        return {
            "dataset": dataset,
            "mode": "dry_run",
            "start_date": request.start_date,
            "end_date": request.end_date,
            "trade_day_count": trade_day_count,
            "estimate": {
                "request_count": trade_day_count,
                "max_expected_rows": max_expected_rows,
                "estimated_storage_mb": round(max_expected_rows * 150 / 1024 / 1024, 2),
            },
        }

    def _sync(
        self,
        *,
        dataset: str,
        request: FullMarketDailySyncRequest | FullMarketDailyBasicSyncRequest,
        fetch: Any,
        normalize_validate: Any,
        write: Any,
        manifest_dataset: str,
    ) -> FullMarketSyncResult:
        self._validate_request(request)
        sync_id = _sync_id(dataset)
        started_at = datetime.now(timezone.utc)
        trade_dates = self.calendar.trade_dates(request.start_date, request.end_date)
        manifest_batch = self.manifest.begin_batch()
        row_count = 0
        success_count = 0
        empty_count = 0
        failed_count = 0
        errors: list[dict[str, str]] = []
        warnings: list[str] = []

        for index, trade_date in enumerate(trade_dates):
            stop_after_current = False
            empty_response = False
            try:
                raw = fetch(trade_date)
                if raw.empty:
                    empty_count += 1
                    empty_response = True
                else:
                    canonical = normalize_validate(raw)
                    write_result = write(canonical)
                    row_count += write_result.rows
                    success_count += 1
                    for path in write_result.paths:
                        code = path.parent.name.removeprefix("code=")
                        manifest_batch.update_asset_dataset(code, manifest_dataset, path)
            except Exception as exc:
                failed_count += 1
                errors.append(
                    {
                        "target": trade_date,
                        "error_type": exc.__class__.__name__,
                        "message": "provider or write step failed",
                    }
                )
                stop_after_current = not request.continue_on_error
            finally:
                if self.progress_callback is not None:
                    self.progress_callback(index + 1, len(trade_dates), "full market sync")
            if stop_after_current:
                break
            if empty_response:
                continue
            if request.sleep_seconds > 0 and index < len(trade_dates) - 1:
                time.sleep(request.sleep_seconds)

        manifest_batch.commit()
        finished_at = datetime.now(timezone.utc)
        result = FullMarketSyncResult(
            dataset=dataset,
            start_date=request.start_date,
            end_date=request.end_date,
            requested_count=len(trade_dates),
            row_count=row_count,
            success_count=success_count,
            skipped_count=0,
            empty_count=empty_count,
            failed_count=failed_count,
            errors=errors,
            warnings=warnings,
            sync_id=sync_id,
        )
        self.run_store.save(
            SyncRunRecord(
                sync_id=sync_id,
                dataset=dataset,
                status=_status(result),
                request={
                    "start_date": request.start_date,
                    "end_date": request.end_date,
                    "coverage_mode": request.coverage_mode,
                    "skip_existing": request.skip_existing,
                    "continue_on_error": request.continue_on_error,
                },
                progress={
                    "total_targets": len(trade_dates),
                    "completed_targets": success_count + empty_count + failed_count,
                },
                checkpoint={
                    "dimension": "trade_date",
                    "last_success": trade_dates[-1] if success_count else None,
                },
                created_at=started_at.isoformat(),
                finished_at=finished_at.isoformat(),
                duration_seconds=(finished_at - started_at).total_seconds(),
                requested_count=result.requested_count,
                row_count=result.row_count,
                success_count=result.success_count,
                skipped_count=result.skipped_count,
                empty_count=result.empty_count,
                failed_count=result.failed_count,
                errors=result.errors,
                warnings=result.warnings,
            )
        )
        return result

    @staticmethod
    def _validate_request(request: FullMarketDailySyncRequest | FullMarketDailyBasicSyncRequest) -> None:
        if request.start_date > request.end_date:
            msg = "start_date must be <= end_date"
            raise ValueError(msg)


def _status(result: FullMarketSyncResult) -> SyncRunStatus:
    if result.failed_count and not result.success_count:
        return SyncRunStatus.FAILED
    if result.failed_count:
        return SyncRunStatus.PARTIAL
    return SyncRunStatus.SUCCESS


def _sync_id(dataset: str) -> str:
    label = dataset.replace(".", "-")
    return f"{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{label}-{uuid4().hex[:8]}"
