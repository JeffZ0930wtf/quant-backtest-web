# Data Coverage Status Slice 4 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enhance data coverage reporting so the system can explain daily and daily basic readiness, health status, and recent sync records.

**Architecture:** `DataCoverageService` computes ready ratios and health labels from current local data, `/data/status` exposes those fields while preserving existing fields, and read-only `GET /data/sync-runs` exposes recent `SyncRunStore` records. This slice does not add any long-running web sync action.

**Tech Stack:** Python 3.10, FastAPI, Pydantic, pandas, pytest, local parquet, JSON sync records.

## Global Constraints

- Current machine must be confirmed before development.
- Work in `D:\Desktop\quant-backtest-web`.
- Use TDD: every production behavior starts with a failing test.
- Do not add `POST /data/sync/full-market`.
- Do not add frontend changes in this slice.
- Preserve existing `/data/status` response fields.

---

### Task 1: Coverage Health Fields

**Files:**
- Modify: `app/data/coverage.py`
- Test: `tests/test_data_coverage.py`

**Interfaces:**
- Produces: `StockCoverage.daily_ready_ratio: float | None`
- Produces: `StockCoverage.daily_basic_ready_ratio: float | None`
- Produces: `StockCoverage.daily_health: str`
- Produces: `StockCoverage.daily_basic_health: str`

- [ ] Write failing test `test_stock_coverage_reports_ready_ratio_and_health`.
- [ ] Run `.\.venv\Scripts\python.exe -m pytest tests\test_data_coverage.py::test_stock_coverage_reports_ready_ratio_and_health -p no:cacheprovider` and confirm RED.
- [ ] Add the four fields to `StockCoverage`.
- [ ] Implement `_health(ready_count, total_count)` with labels: `good` for ratio `>= 0.95`, `warning` for ratio `>= 0.80`, `bad` for nonzero lower ratio, `missing` when total or ready count is zero.
- [ ] Use exact-date counts when `trade_date` is provided; otherwise use file counts as lightweight readiness.
- [ ] Run `.\.venv\Scripts\python.exe -m pytest tests\test_data_coverage.py -p no:cacheprovider` and confirm GREEN.

### Task 2: Sync Runs API

**Files:**
- Modify: `app/api/routes/data.py`
- Test: `tests/test_data_api.py`

**Interfaces:**
- Consumes: `SyncRunStore(settings.paths.data_dir).list(limit=20)`
- Produces API: `GET /data/sync-runs?limit=20 -> list[dict]`

- [ ] Write failing test `test_data_sync_runs_returns_recent_records`.
- [ ] Run `.\.venv\Scripts\python.exe -m pytest tests\test_data_api.py::test_data_sync_runs_returns_recent_records -p no:cacheprovider` and confirm 404 RED.
- [ ] Import `SyncRunStore` in `app/api/routes/data.py`.
- [ ] Add `@router.get("/sync-runs")` returning `[record.to_dict() for record in SyncRunStore(settings.paths.data_dir).list(limit=limit)]`.
- [ ] Run `.\.venv\Scripts\python.exe -m pytest tests\test_data_api.py -p no:cacheprovider` and confirm GREEN.

### Task 3: Status Output Extension

**Files:**
- Modify: `app/api/routes/data.py`
- Modify: `app/cli.py`
- Test: `tests/test_data_api.py`
- Test: `tests/test_data_cli.py`

**Interfaces:**
- Consumes: `StockCoverage.daily_ready_ratio`, `daily_basic_ready_ratio`, `daily_health`, `daily_basic_health`
- Produces: `/data/status` and CLI `data status` fields with the same names.

- [ ] Write failing API test `test_data_status_includes_health_fields`.
- [ ] Write failing CLI test `test_cli_data_status_outputs_health_fields`.
- [ ] Run both tests and confirm RED because fields are missing.
- [ ] Add `daily_ready_ratio`, `daily_basic_ready_ratio`, `daily_health`, and `daily_basic_health` to `/data/status`.
- [ ] Add the same four fields to CLI `data status`.
- [ ] Run `.\.venv\Scripts\python.exe -m pytest tests\test_data_coverage.py tests\test_data_api.py tests\test_data_cli.py -p no:cacheprovider` and confirm GREEN.

### Task 4: Verification and Commit

**Files:**
- Modify: `docs/development-log.md`
- Modify: `docs/superpowers/plans/2026-07-13-data-coverage-status-slice-4.md`

- [ ] Run full pytest: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider`.
- [ ] Run ruff: `.\.venv\Scripts\python.exe -m ruff check --no-cache`.
- [ ] Update development log with Slice 4 changes and exact verification results.
- [ ] Mark completed checkboxes in this plan.
- [ ] Commit and push with message `增强数据覆盖率状态`.
