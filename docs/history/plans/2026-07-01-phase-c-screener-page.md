# Phase C Screener Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a static frontend condition screener page section that calls `POST /screener/run` and displays ranked candidate stocks, indicator fields, and warnings.

**Architecture:** Extend the existing FastAPI-served static frontend in `app/web/static/` without adding React, Vite, npm, or a new frontend build chain. Keep the page as a research workbench: strategy backtest remains available, and the new screener panel shares the same message/error handling style. The backend screener API was completed in Phase B; this phase only adds the user-facing minimum loop.

**Tech Stack:** Python 3.10, FastAPI static files, vanilla HTML/CSS/JavaScript, pytest, ruff.

## Global Constraints

- Current computer is 电脑A.
- Development directory is `D:\Desktop\quant-backtest-web`.
- Do not commit `.env`, `config/settings.toml`, local parquet data, or test caches.
- Use `.\.venv\Scripts\python.exe` for tests.
- Use `pytest -p no:cacheprovider` and `ruff check --no-cache`.
- No frontend build tool in Phase C.
- Phase C consumes existing `POST /screener/run`; do not expand backend `all_a` in this phase.
- Chart-page navigation is represented by a click hook for now; the full chart workbench stays in a later phase.

---

### Task 1: Static Screener Regions

**Files:**
- Modify: `app/web/static/index.html`
- Test: `tests/test_static_frontend.py`

**Interfaces:**
- Consumes: existing `/app` static page.
- Produces: HTML elements `screener-form`, `screener-date`, `screener-universe`, `screener-template`, `screener-sort-field`, `screener-limit`, `screener-run-button`, `screener-table`, and `screener-warnings`.

- [ ] **Step 1: Write failing static HTML test**

Add a test that asserts `/app` contains the screener form IDs and result table IDs.

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_static_frontend.py::test_index_contains_screener_regions -q`
Expected: FAIL because the HTML regions do not exist yet.

- [ ] **Step 3: Add HTML regions**

Add a compact screener form under the existing strategy form and add a results table section in the main result area.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_static_frontend.py::test_index_contains_screener_regions -q`
Expected: PASS.

### Task 2: Screener JavaScript Flow

**Files:**
- Modify: `app/web/static/app.js`
- Test: `tests/test_static_frontend.py`

**Interfaces:**
- Consumes: `POST /screener/run`.
- Produces: `runScreener()`, `buildScreenerRequest()`, `renderScreenerResult()`, `renderScreenerWarnings()`.

- [ ] **Step 1: Write failing JS contract test**

Assert that `app.js` contains `/screener/run`, request-building functions, response-rendering functions, `field_ref`, `ma2`, `ma3`, and a screener-specific running state.

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_static_frontend.py::test_app_js_contains_screener_flow -q`
Expected: FAIL because JavaScript screener flow does not exist.

- [ ] **Step 3: Implement JS minimum flow**

Bind the screener form submit event, normalize stock codes from textarea input, build the `ma2 > ma3` template request, post to `/screener/run`, disable the button while running, and render ranked results.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_static_frontend.py::test_app_js_contains_screener_flow -q`
Expected: PASS.

### Task 3: Screener Styling

**Files:**
- Modify: `app/web/static/styles.css`
- Test: `tests/test_static_frontend.py`

**Interfaces:**
- Consumes: screener HTML classes from Task 1.
- Produces: responsive table, textarea, warning block, and clickable stock styles.

- [ ] **Step 1: Write failing CSS test**

Assert that CSS contains `.screener-form`, `.screener-table`, `.screener-warning-list`, `.stock-link`, and responsive rules that keep the table horizontally scrollable.

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_static_frontend.py::test_styles_contain_screener_rules -q`
Expected: FAIL because CSS rules do not exist.

- [ ] **Step 3: Add CSS**

Keep the existing quiet research-bench visual language and make the candidate table dense, readable, and horizontally scrollable on mobile.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_static_frontend.py::test_styles_contain_screener_rules -q`
Expected: PASS.

### Task 4: Verification, Log, Commit

**Files:**
- Modify: `docs/development-log.md`

**Interfaces:**
- Produces: updated 2026-07-01 development log entry.

- [ ] **Step 1: Run frontend tests**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_static_frontend.py -q`
Expected: PASS.

- [ ] **Step 2: Run full tests**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q`
Expected: PASS.

- [ ] **Step 3: Run ruff**

Run: `.\.venv\Scripts\python.exe -m ruff check --no-cache .`
Expected: PASS.

- [ ] **Step 4: Update development log**

Record Phase C frontend screener changes and verification commands under 2026-07-01 without deleting earlier log entries.

- [ ] **Step 5: Commit**

```bash
git add app tests docs
git commit -m "实现阶段C条件选股页面"
```

## Self-Review

- Spec coverage: Phase C page, candidate table, indicator values, ranking, warnings, and stock-click hook are covered.
- Placeholder scan: no TODO/TBD placeholders.
- Type consistency: HTML IDs match JavaScript bindings and tests.
