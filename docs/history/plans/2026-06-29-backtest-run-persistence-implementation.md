# Backtest Run Persistence Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add local JSON persistence for strategy runs so API/CLI executions return a `backtest_id` and historical runs can be listed or inspected.

**Architecture:** Add a focused `BacktestRunStore` under `app/backtest/runs.py` and keep API/CLI as synchronous callers. Store writes JSON records under `settings.paths.result_dir / "backtests"` using `.tmp` files and `os.replace()`.

**Tech Stack:** Python 3.10, FastAPI, Click, Pydantic, pytest, ruff, local JSON files.

## Global Constraints

- Current computer must be confirmed before development; this implementation is on 电脑A.
- Use TDD: write failing tests before production code for each behavior group.
- First phase remains synchronous and local-file only; no database, async queue, user system, frontend page, deletion, rerun, labels, or notes.
- Store timestamps are UTC ISO 8601 strings ending in `+00:00`.
- Atomic writes use `os.replace(src, dst)`.
- `GET /backtests` first phase returns the latest 100 summaries and does not expose pagination query parameters.
- `POST /strategy/run` failure responses keep string `detail` and add top-level `backtest_id`.
- `GET /backtests/{backtest_id}` returns full local record including `error.traceback`.

---

### Task 1: BacktestRunStore

**Files:**
- Create: `app/backtest/runs.py`
- Test: `tests/test_backtest_runs.py`

**Interfaces:**
- Produces: `BacktestRunStatus`, `BacktestRunRecord`, `BacktestRunSummary`, `BacktestRunStore`
- Produces: `BacktestRunStore.create(strategy_name: str, scope: dict) -> BacktestRunRecord`
- Produces: `BacktestRunStore.save_success(record: BacktestRunRecord, result: dict) -> BacktestRunRecord`
- Produces: `BacktestRunStore.save_failure(record: BacktestRunRecord, error: BaseException | dict) -> BacktestRunRecord`
- Produces: `BacktestRunStore.get(backtest_id: str) -> BacktestRunRecord`
- Produces: `BacktestRunStore.list(limit: int = 100, offset: int = 0) -> list[BacktestRunSummary]`

- [ ] **Step 1: Write failing store tests**

Cover creation, success persistence, failure traceback, summary extraction, `.tmp` ignore, default limit, `offset`, UTC `+00:00`, relative path resolution, and serialization failure.

- [ ] **Step 2: Run store tests and verify expected failure**

Run: `python -m pytest tests/test_backtest_runs.py -q`
Expected: fail because `app.backtest.runs` does not exist.

- [ ] **Step 3: Implement minimal store**

Implement dataclasses/enums, JSON read/write, `os.replace()`, UTC timestamps, `json.dumps()` validation, traceback serialization, and safe summary extraction.

- [ ] **Step 4: Run store tests and verify pass**

Run: `python -m pytest tests/test_backtest_runs.py -q`
Expected: all tests in `tests/test_backtest_runs.py` pass.

### Task 2: API Persistence

**Files:**
- Create: `app/api/routes/backtests.py`
- Modify: `app/api/routes/strategy.py`
- Modify: `app/main.py`
- Test: `tests/test_backtest_run_api.py`

**Interfaces:**
- Consumes: `BacktestRunStore`
- Produces: `GET /backtests`
- Produces: `GET /backtests/{backtest_id}`
- Updates: `POST /strategy/run` success payload includes `backtest_id`
- Updates: `POST /strategy/run` business failure returns HTTP 400 with string `detail` and top-level `backtest_id`
- Updates: `POST /strategy/run` unexpected failure returns HTTP 500 and stores traceback

- [ ] **Step 1: Write failing API tests**

Cover success persistence, business failure response shape, detail retrieval, summary listing, 404, and unexpected exception failure persistence.

- [ ] **Step 2: Run API tests and verify expected failure**

Run: `python -m pytest tests/test_backtest_run_api.py -q`
Expected: fail because routes and persistence wiring are missing.

- [ ] **Step 3: Implement API wiring**

Create `backtests` router, register it in `create_app()`, and modify strategy run route to create running records, save success/failure, and return `JSONResponse` for failures.

- [ ] **Step 4: Run API tests and verify pass**

Run: `python -m pytest tests/test_backtest_run_api.py -q`
Expected: all API persistence tests pass.

### Task 3: CLI Persistence

**Files:**
- Modify: `app/cli.py`
- Test: `tests/test_backtest_run_cli.py`

**Interfaces:**
- Consumes: `BacktestRunStore`
- Updates: `python -m app.cli strategy run ...` JSON output includes `backtest_id`
- Updates: CLI success writes a success JSON record
- Updates: CLI business failure writes a failed JSON record and exits non-zero

- [ ] **Step 1: Write failing CLI tests**

Cover successful strategy run output and failed strategy run persistence.

- [ ] **Step 2: Run CLI tests and verify expected failure**

Run: `python -m pytest tests/test_backtest_run_cli.py -q`
Expected: fail because CLI does not yet persist run records.

- [ ] **Step 3: Implement CLI persistence**

Create `BacktestRunStore` from settings, save successful results, add `backtest_id` to JSON, and save failure records before raising `ClickException`.

- [ ] **Step 4: Run CLI tests and verify pass**

Run: `python -m pytest tests/test_backtest_run_cli.py -q`
Expected: all CLI persistence tests pass.

### Task 4: Documentation And Full Verification

**Files:**
- Modify: `docs/development-log.md`

**Interfaces:**
- Consumes: all implementation tasks.
- Produces: updated reverse-chronological development log entry.

- [ ] **Step 1: Update development log**

Add a top entry for the implementation result without deleting older entries.

- [ ] **Step 2: Run focused and full verification**

Run:

```powershell
python -m pytest tests/test_backtest_runs.py tests/test_backtest_run_api.py tests/test_backtest_run_cli.py -q
python -m pytest
python -m ruff check .
git diff --check
```

Expected: all commands exit 0.

- [ ] **Step 3: Commit**

Commit all implementation, tests, plan, and log changes with message `实现回测结果持久化`.
