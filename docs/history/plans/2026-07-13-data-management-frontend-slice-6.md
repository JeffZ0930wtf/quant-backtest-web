# Data Management Frontend Slice 6 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade the data management workspace so it shows data health, coverage ratios, recent sync records, and safe CLI suggestions while still preventing browser-triggered long full-market sync jobs.

**Architecture:** The frontend consumes enhanced `/data/status` and read-only `/data/sync-runs`. It renders compact status cards, a recent sync table, warnings, and CLI command suggestions. Existing single-day daily basic sync remains available; full-market daily and range daily basic sync are shown as CLI guidance only.

**Tech Stack:** Static HTML, vanilla JavaScript, CSS, pytest static frontend tests, Node syntax check.

## Global Constraints

- Current machine must be confirmed before development.
- Work in `D:\Desktop\quant-backtest-web`.
- Use TDD-style static frontend tests before editing frontend files.
- Do not add a long-running full-market sync web button.
- Preserve the existing data workspace route `#/data`.
- Keep the UI dense and operational.

---

### Task 1: Data Management Markup

**Files:**
- Modify: `app/web/static/index.html`
- Test: `tests/test_static_frontend.py`

**Interfaces:**
- Produces element: `#data-health-summary`
- Produces element: `#sync-runs-table`
- Produces element: `#data-cli-suggestions`
- Preserves element: `#sync-daily-basic-date`

- [ ] Write failing static test `test_data_workspace_contains_health_sync_runs_and_cli_guidance`.
- [ ] Assert HTML contains `data-health-summary`, `sync-runs-table`, and `data-cli-suggestions`.
- [ ] Assert HTML does not contain element id `sync-full-market-daily`.
- [ ] Run `.\.venv\Scripts\python.exe -m pytest tests\test_static_frontend.py::test_data_workspace_contains_health_sync_runs_and_cli_guidance -p no:cacheprovider` and confirm RED.
- [ ] Add a health summary section under `#data-status-grid`.
- [ ] Add a recent sync records table with `id="sync-runs-table"`.
- [ ] Add a CLI suggestions block with commands for `sync-full-market-daily --dry-run` and `sync-daily-basic-range --dry-run`.
- [ ] Run the static test and confirm GREEN.

### Task 2: Frontend State and API Loading

**Files:**
- Modify: `app/web/static/app.js`
- Test: `tests/test_static_frontend.py`

**Interfaces:**
- Consumes API: `GET /data/status?trade_date=YYYYMMDD`
- Consumes API: `GET /data/sync-runs?limit=5`
- Produces state: `STATE.syncRuns: []`
- Produces function: `loadSyncRuns()`
- Produces function: `renderSyncRuns()`

- [ ] Write failing static test `test_app_js_loads_sync_runs_and_health_fields`.
- [ ] Assert JS contains `/data/sync-runs?limit=5`, `daily_health`, `daily_basic_health`, `renderSyncRuns`, and `data-cli-suggestions`.
- [ ] Run the test and confirm RED.
- [ ] Add `syncRuns: []` and `syncRunsLoading: false` to `STATE`.
- [ ] In `loadDataStatus()`, call `loadSyncRuns()` after status succeeds.
- [ ] Implement `loadSyncRuns()` with `requestJson("/data/sync-runs?limit=5")`.
- [ ] Implement `renderSyncRuns()` to populate rows with `created_at`, `dataset`, `status`, `row_count`, and `duration_seconds`.
- [ ] Render `daily_health`, `daily_basic_health`, `daily_ready_ratio`, and `daily_basic_ready_ratio` in `#data-health-summary`.
- [ ] Run the static test and confirm GREEN.

### Task 3: Styling

**Files:**
- Modify: `app/web/static/styles.css`
- Test: `tests/test_static_frontend.py`

**Interfaces:**
- Produces CSS classes: `.health-pill`, `.sync-runs-table`, `.cli-suggestions`

- [ ] Write failing static test `test_data_workspace_styles_health_and_sync_runs`.
- [ ] Assert CSS contains `.health-pill`, `.sync-runs-table`, and `.cli-suggestions`.
- [ ] Run the test and confirm RED.
- [ ] Add compact health pill styles with modifiers for `good`, `warning`, `bad`, and `missing`.
- [ ] Add horizontal overflow protection for sync run table.
- [ ] Add monospace CLI suggestion block styles.
- [ ] Run the static test and confirm GREEN.

### Task 4: Browser-Safe Behavior Checks

**Files:**
- Modify: `tests/test_static_frontend.py`
- Modify: `app/web/static/app.js`

**Interfaces:**
- Ensures no full-market web sync request is present.
- Ensures only existing `POST /data/sync/daily-basic-date` remains as a data sync mutation.

- [ ] Write static test `test_data_workspace_does_not_expose_long_running_full_market_sync`.
- [ ] Assert JS does not contain `/data/sync/full-market` and HTML does not contain `sync-full-market-daily`.
- [ ] Run the test and confirm it passes after frontend changes.
- [ ] If the test fails, remove the long-running web action and keep CLI suggestion text only.

### Task 5: Verification and Commit

**Files:**
- Modify: `docs/development-log.md`
- Modify: `docs/superpowers/plans/2026-07-13-data-management-frontend-slice-6.md`

- [ ] Run targeted tests: `.\.venv\Scripts\python.exe -m pytest tests\test_static_frontend.py -p no:cacheprovider`.
- [ ] Run JS syntax check: `C:\Users\developer\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe --check app\web\static\app.js`.
- [ ] Run full pytest: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider`.
- [ ] Run ruff: `.\.venv\Scripts\python.exe -m ruff check --no-cache`.
- [ ] Update development log with Slice 6 changes and exact verification results.
- [ ] Mark completed checkboxes in this plan.
- [ ] Commit and push with message `增强数据管理页状态展示`.
