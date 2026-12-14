# Phase D Portfolio Backtest Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the first portfolio backtest backend loop for multi-stock A-share strategies using the existing screener module and local market data.

**Architecture:** Add `app/portfolio_backtest/` as a separate engine path, leaving the existing single-asset `app/backtest/` engine unchanged. The first portfolio engine consumes a manual stock universe, runs the existing screener on each backtest date using prior known history, converts ranked candidates into equal target weights under position limits, rebalances a normalized `PortfolioAccount`, and returns portfolio equity, trades, daily positions, daily selections, metrics, payload, and warnings. Add `POST /portfolio-backtest/run` that persists results through the existing `BacktestRunStore`.

**Tech Stack:** Python 3.10, FastAPI, Pydantic v2, pandas, pytest, ruff.

## Global Constraints

- Current computer is 电脑A.
- Development directory is `D:\Desktop\quant-backtest-web`.
- Do not commit `.env`, `config/settings.toml`, local parquet data, or test caches.
- Use `.\.venv\Scripts\python.exe` for tests.
- Use `pytest -p no:cacheprovider` and `ruff check --no-cache`.
- Phase D implements backend only; no portfolio page in this phase.
- First implementation supports `manual` stock universe only.
- First implementation supports daily frequency and no adjust only through existing `MarketHistoryService`.
- Initial portfolio value is normalized to `1.0`.
- Rebalance execution price is the execution date `open`; valuation price is the execution date `close`.
- Candidate selection for an execution date must use market data strictly before that date to avoid future information leakage.

---

### Task 1: Portfolio Models And Account

**Files:**
- Create: `app/portfolio_backtest/__init__.py`
- Create: `app/portfolio_backtest/models.py`
- Create: `app/portfolio_backtest/account.py`
- Test: `tests/test_portfolio_backtest_account.py`

**Interfaces:**
- Produces: `PositionLimit`, `PortfolioBacktestRequest`, `PortfolioBacktestResult`, `PositionSnapshot`, `PortfolioTrade`.
- Produces: `PortfolioAccount.rebalance(target_weights: dict[str, float], execution_prices: dict[str, float], assets: dict[str, AssetRef], trade_date: str) -> list[PortfolioTrade]`.
- Produces: `PortfolioAccount.snapshot(close_prices: dict[str, float], assets: dict[str, AssetRef], trade_date: str) -> PositionSnapshot`.

- [ ] **Step 1: Write failing account tests**

Test normalized initial cash, buying two stocks to target weights, selling one stock when target weight disappears, and snapshot total value.

- [ ] **Step 2: Verify red**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_portfolio_backtest_account.py -q`
Expected: FAIL because `app.portfolio_backtest` does not exist.

- [ ] **Step 3: Implement models and account**

Use normalized value arithmetic. Trades store `trade_date`, `asset`, `side`, `price`, `quantity`, and `amount`. Positions are keyed by `asset.key`.

- [ ] **Step 4: Verify green**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_portfolio_backtest_account.py -q`
Expected: PASS.

### Task 2: Portfolio Backtest Engine

**Files:**
- Create: `app/portfolio_backtest/engine.py`
- Test: `tests/test_portfolio_backtest_engine.py`

**Interfaces:**
- Consumes: `ScreenerEngine`, `ScreenerRequest`, `MarketScope`.
- Produces: `PortfolioBacktestEngine().run(request: PortfolioBacktestRequest, market_data: dict[str, pd.DataFrame]) -> PortfolioBacktestResult`.

- [ ] **Step 1: Write failing engine tests**

Test that a two-stock universe produces trades, equity curve, daily position snapshots, daily selections, and warnings for missing data. Test `max_positions`, `max_weight_per_asset`, and `cash_reserve` constrain target weights.

- [ ] **Step 2: Verify red**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_portfolio_backtest_engine.py -q`
Expected: FAIL because `PortfolioBacktestEngine` does not exist.

- [ ] **Step 3: Implement engine**

Build trading dates from available market data between `start_date` and `end_date`. For each execution date, build screener data using rows `< execution_date`, run screener with `trade_date` equal to the previous available date, keep top `max_positions`, assign equal target weights capped by `max_weight_per_asset`, rebalance at execution-date open, value at execution-date close, and record results.

- [ ] **Step 4: Verify green**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_portfolio_backtest_engine.py -q`
Expected: PASS.

### Task 3: Portfolio Backtest API

**Files:**
- Create: `app/api/routes/portfolio_backtest.py`
- Modify: `app/main.py`
- Test: `tests/test_portfolio_backtest_api.py`

**Interfaces:**
- Produces: `POST /portfolio-backtest/run`.

- [ ] **Step 1: Write failing API tests**

Test successful run returns `backtest_id`, persists a success record, and exposes history detail. Test unsupported `all_a` returns 400 with `backtest_id`. Test invalid screener field returns 400.

- [ ] **Step 2: Verify red**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_portfolio_backtest_api.py -q`
Expected: FAIL because the route does not exist.

- [ ] **Step 3: Implement route**

Create a `BacktestRunStore` record using strategy name `portfolio-screener`. Query `MarketHistoryService` for normalized manual universe assets, run `PortfolioBacktestEngine`, persist `result.to_dict()`, and return `{backtest_id, ...result}`. On `ValueError`, save failed record and return HTTP 400 with `backtest_id`.

- [ ] **Step 4: Verify green**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_portfolio_backtest_api.py -q`
Expected: PASS.

### Task 4: Verification, Log, Commit

**Files:**
- Modify: `docs/development-log.md`

**Interfaces:**
- Produces: updated 2026-07-01 development log entry.

- [ ] **Step 1: Run portfolio tests**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_portfolio_backtest_account.py tests\test_portfolio_backtest_engine.py tests\test_portfolio_backtest_api.py -q`
Expected: PASS.

- [ ] **Step 2: Run full tests**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q`
Expected: PASS.

- [ ] **Step 3: Run ruff**

Run: `.\.venv\Scripts\python.exe -m ruff check --no-cache .`
Expected: PASS.

- [ ] **Step 4: Update development log**

Record Phase D backend portfolio engine changes and verification commands under 2026-07-01 without deleting earlier log entries.

- [ ] **Step 5: Commit**

```bash
git add app tests docs
git commit -m "实现阶段D组合回测引擎"
```

## Self-Review

- Spec coverage: multi-stock account, target weights, max positions, max weight, cash reserve, snapshots, equity, trades, API, and persistence are covered.
- Placeholder scan: no TODO/TBD placeholders.
- Type consistency: request/result/account names are consistent across tasks.
