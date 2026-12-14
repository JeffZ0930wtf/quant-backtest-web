# A Share Data Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement the first backend slice of the A-share data foundation: local `daily_basic` storage/query, Tushare provider contracts, normalization, and sync helpers.

**Architecture:** Keep `daily_basic` separate from OHLCV daily bars. `MarketDataStore` owns parquet paths and upsert writes, `DuckDBMarketData` owns read/query behavior, provider/sync functions own Tushare extraction and unit normalization. Full web sync and frontend controls are later tasks.

**Tech Stack:** Python 3.10, pandas, pyarrow parquet, DuckDB, pytest, ruff, existing FastAPI/CLI codebase.

## Global Constraints

- Current machine must be confirmed before development.
- Work in `D:\Desktop\quant-backtest-web`.
- Use TDD: every production behavior starts with a failing test.
- `daily_basic` data is stored under `data/stock/daily_basic/code=xxxxxx.SZ/data.parquet`.
- `write_daily_basic(overwrite=False)` must upsert by `trade_date`, keep latest row, and sort ascending.
- `_normalize_daily_basic()` converts `total_mv` / `circ_mv` from 万元 to 元 and share fields from 万股 to 股.
- Full-market `daily_basic` sync must support by-`trade_date` fetch and batch upsert.
- Web long-range full-market sync is out of scope for this implementation slice.

---

### Task 1: daily_basic Storage and Query

**Files:**
- Modify: `app/data/storage/parquet_store.py`
- Modify: `app/data/storage/duckdb_market_data.py`
- Test: `tests/test_market_data_store_daily_basic.py`

**Interfaces:**
- Produces: `MarketDataStore.daily_basic_path(code) -> Path`
- Produces: `MarketDataStore.write_daily_basic(data, code, overwrite=False) -> Path`
- Produces: `MarketDataStore.upsert_daily_basic_batch(data, overwrite=False) -> BatchWriteResult`
- Produces: `MarketDataStore.has_daily_basic(code) -> bool`
- Produces: `DuckDBMarketData.daily_basic(code, start_date=None, end_date=None, fields=None) -> pd.DataFrame`

- [ ] Write failing tests for path generation, first write, upsert merge, overwrite, batch upsert, and DuckDB query sorting/filtering.
- [ ] Run targeted tests and confirm they fail because the methods are missing.
- [ ] Implement the storage/query methods with minimal code.
- [ ] Run targeted tests and confirm they pass.

### Task 2: Provider Contract and daily_basic Normalization

**Files:**
- Modify: `app/data/providers/tushare_provider.py`
- Modify: `app/data/sync/market_data.py`
- Test: `tests/test_market_data_sync.py`

**Interfaces:**
- Produces: `TushareProvider.fetch_stock_daily_basic(ts_code, start_date=None, end_date=None, fields=...)`
- Produces: `TushareProvider.fetch_daily_basic_by_trade_date(trade_date, fields=...)`
- Produces: `_normalize_daily_basic(data: pd.DataFrame) -> pd.DataFrame`
- Produces: `sync_stock_daily_basic(provider, store, ts_code, start_date=None, end_date=None) -> SyncResult`
- Produces: `sync_daily_basic_by_trade_date(provider, store, trade_date) -> SyncResult`

- [ ] Write failing tests for provider method calls and field parameters.
- [ ] Write failing tests proving `_normalize_daily_basic()` converts market value and share units.
- [ ] Write failing tests proving single-stock sync and trade-date sync write through store methods.
- [ ] Run targeted tests and confirm they fail for missing behavior.
- [ ] Implement minimal provider/sync code.
- [ ] Run targeted tests and confirm they pass.

### Task 3: Verification and Documentation

**Files:**
- Modify: `docs/development-log.md`

**Interfaces:**
- Consumes: completed Task 1 and Task 2 behavior.

- [ ] Run targeted storage/sync tests.
- [ ] Run full pytest if targeted tests pass.
- [ ] Run ruff.
- [ ] Update development log with exact changes and verification.
- [ ] Commit and push.
