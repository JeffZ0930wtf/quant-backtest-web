# All A Data Foundation Slice 2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement the second backend slice of the full A-share data foundation: `DataManifestService`, provider single-day full-market daily fetch, and `SyncRunStore`.

**Architecture:** Parquet remains the source of truth. Manifest is a derived index for fast coverage checks and can be rebuilt from parquet. Provider adds the `daily(trade_date=...)` contract needed by later full-market sync. SyncRunStore persists batch sync summaries with progress/checkpoint fields but does not implement resume.

**Tech Stack:** Python 3.10, pandas, JSON files, pytest, ruff, existing data storage/provider code.

## Global Constraints

- Current machine must be confirmed before development.
- Work in `D:\Desktop\quant-backtest-web`.
- Use TDD: every production behavior starts with a failing test.
- Do not implement full-market sync service in this slice.
- Do not add web full-market sync.
- Manifest writes must be atomic with `.tmp` + `os.replace()`.

---

### Task 1: DataManifestService

**Files:**
- Add: `app/data/manifest.py`
- Test: `tests/test_data_manifest.py`

**Interfaces:**
- Produces: `DataManifestService.load() -> DataManifest`
- Produces: `DataManifestService.save(manifest) -> None`
- Produces: `DataManifestService.update_asset_dataset(code, dataset, path) -> DataManifestEntry`
- Produces: `DataManifestService.rebuild() -> DataManifest`
- Produces: `DataManifestService.covers_range(code, dataset, start_date, end_date) -> bool`
- Produces: `DataManifestService.has_trade_date(code, dataset, trade_date) -> bool`
- Produces: `DataManifestService.begin_batch() -> DataManifestBatch`

- [x] Write failing tests for empty load default structure.
- [x] Write failing tests for updating one asset dataset from a parquet path.
- [x] Write failing tests for `covers_range()` and `has_trade_date()`.
- [x] Write failing tests for `rebuild()` scanning daily and daily_basic parquet files.
- [x] Write failing tests for batch update committing one manifest file.
- [x] Run targeted tests and confirm they fail because module is missing.
- [x] Implement manifest models and service.
- [x] Run targeted tests and confirm they pass.

### Task 2: Provider fetch_daily_by_trade_date

**Files:**
- Modify: `app/data/providers/tushare_provider.py`
- Modify: `app/data/sync/market_data.py`
- Test: `tests/test_market_data_sync.py`

**Interfaces:**
- Produces: `TushareProvider.fetch_daily_by_trade_date(trade_date, fields=DEFAULT_DAILY_FIELDS) -> pd.DataFrame`
- Extends: `MarketDataProvider` protocol.

- [x] Write failing provider test proving `fetch_daily_by_trade_date()` calls `client.daily(trade_date=..., fields=...)`.
- [x] Run targeted test and confirm it fails because method is missing.
- [x] Implement provider method and protocol contract.
- [x] Run targeted tests and confirm they pass.

### Task 3: SyncRunStore

**Files:**
- Add: `app/data/sync/runs.py`
- Test: `tests/test_sync_run_store.py`

**Interfaces:**
- Produces: `SyncRunStatus = success | partial | failed`
- Produces: `SyncRunRecord`
- Produces: `SyncRunStore.save(record) -> SyncRunRecord`
- Produces: `SyncRunStore.list(limit=20) -> list[SyncRunRecord]`

- [x] Write failing tests for saving a record with request/progress/checkpoint/duration fields.
- [x] Write failing tests for listing newest records first.
- [x] Write failing tests proving `.tmp` files are ignored.
- [x] Run targeted tests and confirm they fail because module is missing.
- [x] Implement sync run store with atomic JSON writes.
- [x] Run targeted tests and confirm they pass.

### Task 4: Verification and Documentation

**Files:**
- Modify: `docs/development-log.md`

**Interfaces:**
- Consumes: completed Task 1-3 behavior.

- [x] Run targeted tests for manifest, provider daily by date, and sync run store.
- [x] Run full pytest.
- [x] Run ruff.
- [x] Update development log with exact changes and verification.
- [ ] Commit and push.
