# Universe Explainability Slice 5 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `all_a` universe resolution auditable by returning mutually exclusive skip reasons, daily/daily basic missing counts, strict filter behavior, and exchange/market/industry/listing-age filters.

**Architecture:** `UniverseDefinition` gains explicit data and strictness options. `UniverseService` resolves `all_a` as a deterministic filter pipeline, recording the first reason each stock is removed. `UniverseResult` remains backward compatible while adding counts and warnings needed by screener and portfolio strategy diagnostics.

**Tech Stack:** Python 3.10, Pydantic, pandas, pytest, local parquet.

## Global Constraints

- Current machine must be confirmed before development.
- Work in `D:\Desktop\quant-backtest-web`.
- Use TDD: every production behavior starts with a failing test.
- Do not change manual universe behavior except adding default result fields.
- Preserve existing `assets`, `raw_count`, `filtered_count`, and `warnings` fields.
- Do not implement ST metadata ingestion in this slice.

---

### Task 1: Universe Models

**Files:**
- Modify: `app/universe/models.py`
- Test: `tests/test_universe_service.py`

**Interfaces:**
- Produces: `UniverseDefinition.required_daily_basic_date: str | None`
- Produces: `UniverseDefinition.strict_filters: bool = False`
- Produces: `UniverseResult.missing_daily_count: int = 0`
- Produces: `UniverseResult.missing_daily_basic_count: int = 0`
- Produces: `UniverseResult.skip_reasons: dict[str, int] = {}`

- [ ] Write failing test `test_universe_result_exposes_skip_reason_fields`.
- [ ] Run `.\.venv\Scripts\python.exe -m pytest tests\test_universe_service.py::test_universe_result_exposes_skip_reason_fields -p no:cacheprovider` and confirm RED.
- [ ] Add the new fields to `UniverseDefinition` and `UniverseResult`.
- [ ] Ensure manual universe returns `skip_reasons={}`, `missing_daily_count=0`, and `missing_daily_basic_count=0`.
- [ ] Run `.\.venv\Scripts\python.exe -m pytest tests\test_universe_service.py -p no:cacheprovider` and confirm GREEN.

### Task 2: Deterministic All-A Filter Pipeline

**Files:**
- Modify: `app/universe/service.py`
- Test: `tests/test_universe_service.py`

**Interfaces:**
- Consumes: `UniverseDefinition.exchanges`, `markets`, `industries`, `min_list_days`, `local_data_only`
- Produces: mutually exclusive `skip_reasons`

- [ ] Write failing test `test_all_a_skip_reasons_are_mutually_exclusive_and_auditable`.
- [ ] Test data must include four stocks: one wrong exchange, one wrong market, one missing daily, one passing stock.
- [ ] Assert `raw_count == filtered_count + sum(skip_reasons.values())`.
- [ ] Run the test and confirm RED because `skip_reasons` is absent or incomplete.
- [ ] Refactor `_resolve_all_a()` to process rows one by one through this order: `list_status`, `exchange`, `market`, `industry`, `min_list_days`, `exclude_st`, `local_data_only`, `required_daily_basic_date`.
- [ ] For each rejected row, increment only the first matching reason.
- [ ] Keep accepted rows in final asset order by `ts_code`.
- [ ] Run `.\.venv\Scripts\python.exe -m pytest tests\test_universe_service.py -p no:cacheprovider` and confirm GREEN.

### Task 3: Listing Age and Daily Basic Requirement

**Files:**
- Modify: `app/universe/service.py`
- Test: `tests/test_universe_service.py`

**Interfaces:**
- Consumes: `TradingCalendarService.count_trade_days(list_date, trade_date)`
- Consumes: `MarketDataStore.has_daily_basic(code)`
- Consumes: `DataManifestService.has_trade_date(code, "daily_basic", required_daily_basic_date)`

- [ ] Write failing test `test_all_a_min_list_days_uses_trade_calendar`.
- [ ] Write failing test `test_all_a_required_daily_basic_date_filters_missing_assets`.
- [ ] Run both tests and confirm RED.
- [ ] Inject `TradingCalendarService` inside `UniverseService` using `self.market_data.store`.
- [ ] Implement `min_list_days` using trading-day count from `list_date` to `trade_date`.
- [ ] Implement `required_daily_basic_date`: keep a stock only when daily basic parquet exists and has that trade date.
- [ ] Populate `missing_daily_basic_count` from `skip_reasons["missing_daily_basic"]`.
- [ ] Run `.\.venv\Scripts\python.exe -m pytest tests\test_universe_service.py -p no:cacheprovider` and confirm GREEN.

### Task 4: ST Strict Filter Semantics

**Files:**
- Modify: `app/universe/service.py`
- Test: `tests/test_universe_service.py`

**Interfaces:**
- Consumes: `UniverseDefinition.exclude_st`
- Consumes: `UniverseDefinition.strict_filters`
- Produces warning: `exclude_st ignored because ST metadata unavailable`

- [ ] Write failing test `test_all_a_exclude_st_without_metadata_warns_when_not_strict`.
- [ ] Write failing test `test_all_a_exclude_st_without_metadata_fails_when_strict`.
- [ ] Run both tests and confirm RED.
- [ ] If `exclude_st=True` and stock_basic lacks `is_st`, then return a warning when `strict_filters=False`.
- [ ] If `exclude_st=True` and stock_basic lacks `is_st`, raise `ValueError("exclude_st requires ST metadata")` when `strict_filters=True`.
- [ ] If `is_st` exists, filter `True`, `"1"`, `"Y"`, and `"ST"` as ST values.
- [ ] Run `.\.venv\Scripts\python.exe -m pytest tests\test_universe_service.py -p no:cacheprovider` and confirm GREEN.

### Task 5: Integration Verification and Commit

**Files:**
- Modify: `docs/development-log.md`
- Modify: `docs/superpowers/plans/2026-07-13-universe-explainability-slice-5.md`

- [ ] Run targeted tests: `.\.venv\Scripts\python.exe -m pytest tests\test_universe_service.py tests\test_screener_engine.py tests\test_screener_api.py tests\test_portfolio_backtest_engine.py -p no:cacheprovider`.
- [ ] Run full pytest: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider`.
- [ ] Run ruff: `.\.venv\Scripts\python.exe -m ruff check --no-cache`.
- [ ] Update development log with Slice 5 changes and exact verification results.
- [ ] Mark completed checkboxes in this plan.
- [ ] Commit and push with message `增强全A股票池解释能力`.
