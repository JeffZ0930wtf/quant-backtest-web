# Phase E Portfolio Backtest Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a static frontend portfolio backtest page section that calls `POST /portfolio-backtest/run` and displays portfolio equity, trades, positions, and daily selections.

**Architecture:** Extend the existing FastAPI-served vanilla frontend in `app/web/static/`. Keep the existing single-asset example strategy form for regression use, add a portfolio backtest form as the primary strategy research entry, and enhance `renderResult()` so history details can display both single-asset and portfolio result shapes. Do not add React, Vite, npm, or a charting library in Phase E.

**Tech Stack:** Python 3.10, FastAPI static files, vanilla HTML/CSS/JavaScript, pytest, ruff.

## Global Constraints

- Current computer is 电脑A.
- Development directory is `D:\Desktop\quant-backtest-web`.
- Do not commit `.env`, `config/settings.toml`, local parquet data, or test caches.
- Use `.\.venv\Scripts\python.exe` for tests.
- Use `pytest -p no:cacheprovider` and `ruff check --no-cache`.
- Phase E implements frontend only; backend portfolio API already exists.
- No frontend build tool in Phase E.
- First portfolio UI supports manual stock universe only.
- First portfolio UI uses the existing `ma2 > ma3` or `close > 0` backend-compatible template shape; advanced strategy editing stays for later phases.

---

### Task 1: Portfolio Backtest HTML Regions

**Files:**
- Modify: `app/web/static/index.html`
- Test: `tests/test_static_frontend.py`

**Interfaces:**
- Produces: HTML IDs `portfolio-form`, `portfolio-universe`, `portfolio-start-date`, `portfolio-end-date`, `portfolio-max-positions`, `portfolio-max-weight`, `portfolio-cash-reserve`, `portfolio-run-button`, `positions-table`, `daily-selections-table`.

- [ ] **Step 1: Write failing static HTML test**

Add `test_index_contains_portfolio_backtest_regions()` asserting all portfolio form and result region IDs exist.

- [ ] **Step 2: Verify red**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_static_frontend.py::test_index_contains_portfolio_backtest_regions -q`
Expected: FAIL because the portfolio page regions do not exist yet.

- [ ] **Step 3: Add HTML**

Add a portfolio form in the left rail and add positions/daily selections result tables in the result area.

- [ ] **Step 4: Verify green**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_static_frontend.py::test_index_contains_portfolio_backtest_regions -q`
Expected: PASS.

### Task 2: Portfolio JavaScript Flow

**Files:**
- Modify: `app/web/static/app.js`
- Test: `tests/test_static_frontend.py`

**Interfaces:**
- Consumes: `POST /portfolio-backtest/run`.
- Produces: `runPortfolioBacktest()`, `buildPortfolioBacktestRequest()`, `renderPortfolioDetails()`, `renderPositions()`, `renderDailySelections()`.

- [ ] **Step 1: Write failing JS contract test**

Assert `app.js` contains `/portfolio-backtest/run`, portfolio request builder, portfolio renderer, and `position_limits`.

- [ ] **Step 2: Verify red**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_static_frontend.py::test_app_js_contains_portfolio_backtest_flow -q`
Expected: FAIL because JavaScript portfolio flow does not exist.

- [ ] **Step 3: Implement JS**

Bind portfolio form submit, normalize stock codes, build `PortfolioBacktestRequest`, call `/portfolio-backtest/run`, reuse `renderResult()` for metrics/equity/trades, and render latest positions plus daily selections.

- [ ] **Step 4: Verify green**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_static_frontend.py::test_app_js_contains_portfolio_backtest_flow -q`
Expected: PASS.

### Task 3: Portfolio Page Styling

**Files:**
- Modify: `app/web/static/styles.css`
- Test: `tests/test_static_frontend.py`

**Interfaces:**
- Consumes: portfolio form/table classes from Task 1.
- Produces: `.portfolio-form`, `.portfolio-detail-grid`, `.positions-table`, `.daily-selections-table`, `.compact-json`.

- [ ] **Step 1: Write failing CSS test**

Assert CSS contains portfolio form/table classes and horizontal scroll support.

- [ ] **Step 2: Verify red**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_static_frontend.py::test_styles_contain_portfolio_backtest_rules -q`
Expected: FAIL because CSS rules do not exist.

- [ ] **Step 3: Add CSS**

Keep the existing dense research-workbench style; make portfolio tables compact and mobile-safe.

- [ ] **Step 4: Verify green**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_static_frontend.py::test_styles_contain_portfolio_backtest_rules -q`
Expected: PASS.

### Task 4: Verification, Log, Commit

**Files:**
- Modify: `docs/development-log.md`

**Interfaces:**
- Produces: updated 2026-07-01 development log entry.

- [ ] **Step 1: Run frontend tests**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_static_frontend.py -q`
Expected: PASS.

- [ ] **Step 2: Run JavaScript syntax check**

Run: `C:\Users\developer\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe --check app\web\static\app.js`
Expected: exit code 0.

- [ ] **Step 3: Run full tests**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q`
Expected: PASS.

- [ ] **Step 4: Run ruff**

Run: `.\.venv\Scripts\python.exe -m ruff check --no-cache .`
Expected: PASS.

- [ ] **Step 5: Update development log**

Record Phase E portfolio frontend changes and verification commands under 2026-07-01 without deleting earlier log entries.

- [ ] **Step 6: Commit**

```bash
git add app tests docs
git commit -m "实现阶段E组合回测页面"
```

## Self-Review

- Spec coverage: portfolio run page, equity, trades, positions, daily selections, history result rendering, and responsive tables are covered.
- Placeholder scan: no TODO/TBD placeholders.
- Type consistency: HTML IDs match JavaScript bindings and tests.
