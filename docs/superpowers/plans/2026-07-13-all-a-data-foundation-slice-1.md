# All A Data Foundation Slice 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement the first backend slice of the full A-share data foundation: expanded `stock_basic` schema, normalize layer, schema validation, trading calendar service, and bulk parquet upsert primitives.

**Architecture:** Provider fetches raw Tushare data. Normalize layer converts field names, types, and units. Schema validation blocks invalid canonical data before storage. Store writes canonical parquet. Later slices add manifest, sync runs, full-market sync service, coverage, universe, CLI, and frontend.

**Tech Stack:** Python 3.10, pandas, pyarrow parquet, DuckDB, pytest, ruff, existing FastAPI/CLI codebase.

## Global Constraints

- Current machine must be confirmed before development.
- Work in `D:\Desktop\quant-backtest-web`.
- Use TDD: every production behavior starts with a failing test.
- `parquet` is the source of truth; manifest is out of scope for this slice.
- Normalize and schema validation are write-boundary responsibilities.
- FactorEngine, CoverageService, and UniverseService must read canonical data only and must not do Tushare unit conversion.
- Do not add web full-market sync.

---

### Task 1: Expand stock_basic Schema

**Files:**
- Modify: `app/data/providers/tushare_provider.py`
- Modify: `app/data/storage/parquet_store.py`
- Test: `tests/test_market_data_sync.py`
- Test: `tests/test_market_data_store_stock_basic.py` or existing storage test file if already present.

**Interfaces:**
- Produces: `DEFAULT_STOCK_BASIC_FIELDS` includes `exchange`, `list_status`, `delist_date`, `is_hs`.
- Produces: `MarketDataStore.write_stock_basic()` de-duplicates by `ts_code`, keeping the last row.

- [x] Write failing provider test proving `fetch_stock_basic()` default fields include the expanded schema.
- [x] Write failing storage test proving duplicate `ts_code` rows are de-duplicated on write.
- [x] Run targeted tests and confirm they fail for missing behavior.
- [x] Implement expanded fields and stock basic de-duplication.
- [x] Run targeted tests and confirm they pass.

### Task 2: Normalize Layer

**Files:**
- Add: `app/data/normalize.py`
- Modify: `app/data/sync/market_data.py`
- Test: `tests/test_data_normalize.py`
- Update existing tests that import `_normalize_daily_basic`.

**Interfaces:**
- Produces: `normalize_daily_bars(data: pd.DataFrame) -> pd.DataFrame`
- Produces: `normalize_daily_basic(data: pd.DataFrame) -> pd.DataFrame`
- Produces: `normalize_stock_basic(data: pd.DataFrame) -> pd.DataFrame`

- [x] Write failing tests for daily normalization: `vol -> volume`, `amount` 千元 -> 元, `trade_date` string.
- [x] Write failing tests for daily basic normalization: market value 万元 -> 元, share 万股 -> 股, `close` preserved.
- [x] Write failing tests for stock basic normalization: date fields string/null and duplicate handling delegated to store/schema.
- [x] Run targeted tests and confirm they fail because module/functions are missing.
- [x] Move current private normalization code into `app/data/normalize.py`.
- [x] Update sync functions to call normalize layer.
- [x] Run targeted tests and confirm they pass.

### Task 3: Schema Validation

**Files:**
- Add: `app/data/schema.py`
- Modify: `app/data/sync/market_data.py`
- Test: `tests/test_data_schema.py`

**Interfaces:**
- Produces: `validate_daily(data: pd.DataFrame) -> pd.DataFrame`
- Produces: `validate_daily_basic(data: pd.DataFrame) -> pd.DataFrame`
- Produces: `validate_stock_basic(data: pd.DataFrame) -> pd.DataFrame`

- [x] Write failing tests that valid daily data passes unchanged.
- [x] Write failing tests that daily data with missing `ts_code`, missing `trade_date`, or `close <= 0` raises `ValueError`.
- [x] Write failing tests that daily basic data with negative `total_mv` or missing `trade_date` raises `ValueError`.
- [x] Write failing tests that stock basic missing `ts_code` raises `ValueError`.
- [x] Run targeted tests and confirm they fail because module/functions are missing.
- [x] Implement validation helpers.
- [x] Update sync functions to validate after normalize and before store writes.
- [x] Run targeted tests and confirm they pass.

### Task 4: TradingCalendarService

**Files:**
- Add: `app/data/calendar.py`
- Test: `tests/test_trading_calendar_service.py`

**Interfaces:**
- Produces: `TradingCalendarService.is_trade_date(date) -> bool`
- Produces: `TradingCalendarService.previous_trade_date(date) -> str`
- Produces: `TradingCalendarService.trade_dates(start_date, end_date) -> list[str]`
- Produces: `TradingCalendarService.lookback_trade_date(date, bars) -> str`
- Produces: `TradingCalendarService.latest_trade_date(on_or_before=None) -> str`
- Produces: `TradingCalendarService.count_trade_days(start_date, end_date) -> int`

- [x] Write failing tests against a local trade calendar parquet.
- [x] Include a test proving the same service instance caches the calendar read.
- [x] Include a test proving missing calendar raises a clear `ValueError`.
- [x] Run targeted tests and confirm they fail because service is missing.
- [x] Implement service with lazy in-memory cache.
- [x] Run targeted tests and confirm they pass.

### Task 5: Bulk Parquet Upsert Primitives

**Files:**
- Modify: `app/data/storage/parquet_store.py`
- Test: `tests/test_market_data_store_bulk_upsert.py`

**Interfaces:**
- Produces: `MarketDataStore.bulk_upsert_daily_bars(data, overwrite=False) -> BatchWriteResult`
- Produces: `MarketDataStore.bulk_upsert_daily_basic(data, overwrite=False) -> BatchWriteResult`

- [x] Write failing tests proving daily bars are grouped by `ts_code` and upserted into each code path.
- [x] Write failing tests proving duplicate `trade_date` keeps the last row.
- [x] Write failing tests proving `overwrite=True` replaces existing per-code data.
- [x] Write failing tests proving missing `ts_code` raises `ValueError`.
- [x] Run targeted tests and confirm they fail because methods are missing.
- [x] Implement bulk upsert using existing per-code write helpers.
- [x] Run targeted tests and confirm they pass.

### Task 6: Verification and Documentation

**Files:**
- Modify: `docs/development-log.md`

**Interfaces:**
- Consumes: completed Task 1-5 behavior.

- [x] Run targeted tests for normalize, schema, calendar, storage, and sync.
- [x] Run full pytest.
- [x] Run ruff.
- [x] Update development log with exact changes and verification.
- [ ] Commit and push.
