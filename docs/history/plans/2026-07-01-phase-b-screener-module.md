# Phase B Screener Module Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the backend condition screener module and `/screener/run` API so a strategy or website page can request candidate stocks for a specific date.

**Architecture:** Add `app/screener/` with Pydantic models, rule evaluation, and a `ScreenerEngine` that consumes prepared local market data and the existing indicator library. Add a FastAPI route that accepts a manual stock universe, runs the engine synchronously, and returns ranked candidates plus warnings. Keep frontend screener page work for Phase C.

**Tech Stack:** Python 3.10, FastAPI, Pydantic v2, pandas, DuckDB, pytest, ruff.

## Global Constraints

- Current computer is 电脑A.
- Development directory is `D:\Desktop\quant-backtest-web`.
- Do not commit `.env` or `config/settings.toml`.
- Use `.\.venv\Scripts\python.exe` for tests.
- Use `pytest -p no:cacheprovider` and `ruff check --no-cache`.
- Phase B implements backend screener only; no new website page in this phase.
- First implementation supports `manual` universe. `all_a` stays in the model but can return a clear unsupported error until stock-basic based expansion is implemented.

---

### Task 1: Screener Models And Rule Evaluation

**Files:**
- Create: `app/screener/__init__.py`
- Create: `app/screener/models.py`
- Create: `app/screener/rules.py`
- Test: `tests/test_screener_rules.py`

**Interfaces:**
- Produces: `ScreenerRequest`, `ScreenerFilter`, `ScreenerSort`, `ScreenerResponse`.
- Produces: `evaluate_filters(row: dict[str, object], filters: list[ScreenerFilter]) -> bool`.

- [ ] **Step 1: Write failing tests**

Test `>`, `>=`, `<`, `<=`, `==`, `!=`, `field_ref`, missing field behavior, and sorting direction parsing.

- [ ] **Step 2: Verify tests fail**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_screener_rules.py -q`
Expected: FAIL because `app.screener` does not exist.

- [ ] **Step 3: Implement models and rules**

Implement structured Pydantic models and deterministic rule evaluation. Missing fields should raise `ValueError("Screener field not found: <field>")`.

- [ ] **Step 4: Verify tests pass**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_screener_rules.py -q`
Expected: PASS.

### Task 2: Screener Engine

**Files:**
- Create: `app/screener/engine.py`
- Test: `tests/test_screener_engine.py`

**Interfaces:**
- Produces: `ScreenerEngine().run(request: ScreenerRequest, market_data: dict[str, pd.DataFrame]) -> ScreenerResponse`.

- [ ] **Step 1: Write failing tests**

Test that a manual universe can select stocks with `close > value`, compare `ma2 > ma3`, sort by `amount desc`, apply `limit`, and warn for missing market data.

- [ ] **Step 2: Verify tests fail**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_screener_engine.py -q`
Expected: FAIL because `ScreenerEngine` does not exist.

- [ ] **Step 3: Implement engine**

For each stock, select history through `trade_date`, calculate requested indicators, flatten indicator points at `trade_date`, evaluate filters, sort, limit, and return ranked results.

- [ ] **Step 4: Verify tests pass**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_screener_engine.py -q`
Expected: PASS.

### Task 3: Screener API

**Files:**
- Create: `app/api/routes/screener.py`
- Modify: `app/main.py`
- Test: `tests/test_screener_api.py`

**Interfaces:**
- Produces: `POST /screener/run`.

- [ ] **Step 1: Write failing API tests**

Test successful manual universe screening with local parquet data. Test unknown indicator returns 400, invalid field returns 400, and unsupported `all_a` returns 400.

- [ ] **Step 2: Verify tests fail**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_screener_api.py -q`
Expected: FAIL because route does not exist.

- [ ] **Step 3: Implement route**

Build a `MarketScope` from normalized stock codes, query `MarketHistoryService`, run `ScreenerEngine`, and return JSON. Do not auto-sync in Phase B API yet; data preparation integration for screener can be added after the engine contract stabilizes.

- [ ] **Step 4: Verify tests pass**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_screener_api.py -q`
Expected: PASS.

### Task 4: Full Verification, Log, Commit

**Files:**
- Modify: `docs/development-log.md`

**Interfaces:**
- Produces: updated daily log for 2026-07-01.

- [ ] **Step 1: Run full tests**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q`
Expected: all tests pass.

- [ ] **Step 2: Run ruff**

Run: `.\.venv\Scripts\python.exe -m ruff check --no-cache .`
Expected: all checks pass.

- [ ] **Step 3: Update development log**

Record Phase B backend screener changes and verification commands.

- [ ] **Step 4: Commit**

```bash
git add app tests docs
git commit -m "实现阶段B条件选股模块"
```

## Self-Review

- Spec coverage: manual universe, indicator reuse, field filters, `field_ref`, sorting, limit, warnings, and `/screener/run` are covered.
- Placeholder scan: no TODO/TBD placeholders.
- Type consistency: `ScreenerRequest`, `ScreenerResponse`, `ScreenerEngine`, and `POST /screener/run` are consistent across tasks.
