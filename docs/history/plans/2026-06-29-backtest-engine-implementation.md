# Backtest Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the first-phase backtest engine that turns daily signal strategies into standardized trades, equity curves, metrics, ignored signal diagnostics, and warnings.

**Architecture:** Add `app/backtest/` for engine-owned account logic. Strategies that use the new signal interface return `buy`, `sell`, or `hold`; `BacktestEngine` handles execution at daily open, valuation at daily close, and produces the existing `StrategyResult` schema.

**Tech Stack:** Python 3.10, dataclasses, pandas, pytest, ruff, FastAPI/Click existing entrypoints.

## Global Constraints

- First phase supports daily, single-asset, all-in buy, all-out sell.
- Initial capital is normalized to `1.0`.
- Signal strategies can only see history before `execution_date`; no current-day full bar is exposed.
- Execute at current trading day's `open`; value at current trading day's `close`.
- Engine diagnostics go into `payload.ignored_signals` and `payload.warnings`.
- `StrategyResult.to_dict()` top-level fields remain unchanged.
- Keep `buy-and-hold` as `custom`; migrate `ma5-cross` to `signal`.

---

### Task 1: Backtest Models And Portfolio

**Files:**
- Create: `app/backtest/__init__.py`
- Create: `app/backtest/models.py`
- Create: `app/backtest/portfolio.py`
- Test: `tests/test_backtest_portfolio.py`

**Interfaces:**
- Produces: `Signal`, `BacktestContext`, `IgnoredSignal`, `BacktestWarning`, `Portfolio`
- Produces: `Portfolio.buy_all(asset, trade_date, execution_price) -> TradeRecord | None`
- Produces: `Portfolio.sell_all(asset, trade_date, execution_price) -> TradeRecord | None`
- Produces: `Portfolio.value(close_price) -> float`

- [ ] **Step 1: Write failing portfolio tests**

Create tests covering full buy, duplicate buy ignored, full sell, duplicate sell ignored, and current value.

- [ ] **Step 2: Run portfolio tests and verify RED**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_backtest_portfolio.py`

Expected: fail because `app.backtest` does not exist.

- [ ] **Step 3: Implement models and portfolio**

Implement only the dataclasses and normalized single-asset portfolio needed by the tests.

- [ ] **Step 4: Run portfolio tests and verify GREEN**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_backtest_portfolio.py`

Expected: pass.

### Task 2: Backtest Engine Loop

**Files:**
- Create: `app/backtest/engine.py`
- Test: `tests/test_backtest_engine.py`

**Interfaces:**
- Consumes: `Signal`, `BacktestContext`, `BacktestWarning`, `Portfolio`
- Produces: `BacktestEngine.run(strategy, scope, market_data) -> StrategyResult`
- Requires signal strategy attributes: `name`, `required_history_bars`, `generate_signal(context)`

- [ ] **Step 1: Write failing engine tests**

Cover open execution, close valuation, no current-day bar in context history, ignored signals in payload, history warnings in payload, missing `open` error, invalid signal error.

- [ ] **Step 2: Run engine tests and verify RED**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_backtest_engine.py`

Expected: fail because `BacktestEngine` does not exist.

- [ ] **Step 3: Implement engine**

Implement daily single-asset loop, diagnostics payload, metrics, and validation.

- [ ] **Step 4: Run engine tests and verify GREEN**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_backtest_engine.py`

Expected: pass.

### Task 3: Strategy Metadata And Runner Integration

**Files:**
- Modify: `app/strategy/base.py`
- Modify: `app/strategy/registry.py`
- Modify: `app/strategy/runner.py`
- Test: `tests/test_strategy_runner.py`

**Interfaces:**
- Produces: `StrategyType`
- Produces: `StrategySpec(name, strategy, strategy_type)`
- Produces: `get_strategy(name) -> StrategySpec`
- Runner dispatches `signal` strategies to `BacktestEngine`; `custom` strategies use existing `run(context)`.

- [ ] **Step 1: Write failing runner tests**

Assert registry returns metadata and runner dispatches signal strategies through the engine without breaking custom strategies.

- [ ] **Step 2: Run runner tests and verify RED**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_strategy_runner.py`

Expected: fail because registry still returns only a strategy instance.

- [ ] **Step 3: Implement registry metadata and runner dispatch**

Keep CLI/API call sites compatible by letting them pass the returned `StrategySpec` into `run_strategy`.

- [ ] **Step 4: Run runner tests and verify GREEN**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_strategy_runner.py`

Expected: pass.

### Task 4: Migrate `ma5-cross` To Signal Strategy

**Files:**
- Modify: `app/strategy/examples.py`
- Modify: `tests/test_moving_average_strategy.py`
- Modify: `tests/test_strategy_entrypoints.py`

**Interfaces:**
- Consumes: `SignalStrategy` semantics from `base.py`
- Produces: `Ma5CrossStrategy.generate_signal(context) -> Signal`

- [ ] **Step 1: Write failing migration tests**

Update MA5 tests to include `open` prices and expect engine output in `payload.ignored_signals` and `payload.warnings`.

- [ ] **Step 2: Run MA5 and entrypoint tests and verify RED**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_moving_average_strategy.py tests/test_strategy_entrypoints.py`

Expected: fail until `ma5-cross` uses signal engine and data includes `open`.

- [ ] **Step 3: Implement MA5 signal strategy**

Move cash/position/equity logic out of `Ma5CrossStrategy`; keep only MA5 signal generation.

- [ ] **Step 4: Run MA5 and entrypoint tests and verify GREEN**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_moving_average_strategy.py tests/test_strategy_entrypoints.py`

Expected: pass.

### Task 5: Final Verification And Documentation

**Files:**
- Modify: `docs/development-log.md`

**Interfaces:**
- No new runtime interfaces.

- [ ] **Step 1: Update development log**

Add a reverse-chronological 2026-06-29 entry describing the first-phase backtest engine.

- [ ] **Step 2: Run full verification**

Run: `.\.venv\Scripts\python.exe -m pytest`

Run: `.\.venv\Scripts\python.exe -m ruff check .`

Expected: pytest passes and ruff reports `All checks passed!`.

- [ ] **Step 3: Commit**

Stage implementation files, tests, `.gitignore`, plan, and development log. Do not stage `.obsidian/`.
