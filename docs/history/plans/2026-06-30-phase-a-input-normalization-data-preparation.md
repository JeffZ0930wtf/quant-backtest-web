# Phase A Input Normalization And Data Preparation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make strategy runs accept natural A-share stock codes and automatically prepare missing local market data before backtesting.

**Architecture:** Add a small asset-normalization module that turns website/CLI inputs such as `002074` into `AssetRef(asset_type="stock", code="002074.SZ")`. Add a data-preparation service that wraps existing availability and scope-sync services, then call it from `POST /strategy/run` before querying history. Keep the current single-asset backtest engine unchanged.

**Tech Stack:** Python 3.10, FastAPI, Pydantic v2, pandas, DuckDB, pytest, ruff, static HTML/CSS/JS.

## Global Constraints

- Current computer is 电脑A.
- Development directory is `D:\Desktop\quant-backtest-web`.
- Do not commit `.env` or `config/settings.toml`.
- Use `.\.venv\Scripts\python.exe` for tests and tooling.
- Use `pytest -p no:cacheprovider` and `ruff check --no-cache` to avoid local cache permission noise.
- Backtest execution remains daily by default; remove user-facing “日线 / 单资产” emphasis from the static page.
- Stage A does not implement multi-stock portfolio backtesting yet.

---

### Task 1: Asset Code Normalization

**Files:**
- Create: `app/assets/__init__.py`
- Create: `app/assets/normalization.py`
- Modify: `app/market/scope.py`
- Test: `tests/test_asset_normalization.py`

**Interfaces:**
- Produces: `normalize_stock_code(input_text: str) -> AssetRef`
- Produces: `AssetRef.parse(value: str) -> AssetRef` accepting both existing `stock:000001.SZ` and natural stock inputs.

- [ ] **Step 1: Write failing tests**

```python
from app.assets.normalization import normalize_stock_code
from app.market.scope import AssetRef


def test_normalize_stock_code_infers_sz_market():
    asset = normalize_stock_code("002074")
    assert asset.model_dump(mode="json") == {"asset_type": "stock", "code": "002074.SZ"}


def test_asset_ref_parse_accepts_existing_and_natural_stock_formats():
    assert AssetRef.parse("stock:000001.SZ").key == "stock:000001.SZ"
    assert AssetRef.parse("600000").key == "stock:600000.SH"
```

- [ ] **Step 2: Verify tests fail**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_asset_normalization.py -q`
Expected: FAIL because `app.assets.normalization` does not exist.

- [ ] **Step 3: Implement normalization**

Create `normalize_stock_code`, infer `.SZ` for prefixes `0`, `2`, `3`, infer `.SH` for prefixes `6`, `9`, and reject empty or malformed values.

- [ ] **Step 4: Verify tests pass**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_asset_normalization.py -q`
Expected: PASS.

### Task 2: Data Preparation Service

**Files:**
- Create: `app/data/preparation.py`
- Test: `tests/test_data_preparation.py`

**Interfaces:**
- Produces: `DataPreparationService(provider: MarketDataProvider, store: MarketDataStore).prepare(scope: MarketScope) -> dict[str, PreparedAsset]`
- Produces status values: `ready`, `missing`, `sync_failed`.

- [ ] **Step 1: Write failing tests**

```python
from app.data.preparation import DataPreparationService


def test_prepare_syncs_missing_stock_data(tmp_path):
    result = DataPreparationService(provider=FakeProvider(), store=MarketDataStore(tmp_path)).prepare(scope)
    assert result["stock:000001.SZ"].status == "ready"
    assert result["stock:000001.SZ"].synced is True
```

- [ ] **Step 2: Verify tests fail**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_data_preparation.py -q`
Expected: FAIL because `app.data.preparation` does not exist.

- [ ] **Step 3: Implement service**

Use `DataAvailabilityService` before and after `ScopeSyncService.ensure(scope)`. Convert provider exceptions to `sync_failed`.

- [ ] **Step 4: Verify tests pass**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_data_preparation.py -q`
Expected: PASS.

### Task 3: Strategy API Auto-Preparation

**Files:**
- Modify: `app/api/routes/strategy.py`
- Test: `tests/test_backtest_run_api.py`

**Interfaces:**
- Consumes: `DataPreparationService.prepare(scope)`
- Produces: `POST /strategy/run` that syncs missing data before calling `run_strategy`.

- [ ] **Step 1: Write failing API tests**

Add a test that posts natural stock code `000001`, uses a fake provider, and verifies missing data is synced before the strategy runs.

- [ ] **Step 2: Verify test fails**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_backtest_run_api.py -q`
Expected: FAIL because API does not prepare missing data and does not accept natural code payloads yet.

- [ ] **Step 3: Implement route wiring**

Add `create_data_provider(settings)` helper, call `DataPreparationService` before `run_strategy`, and return a 400 with clear message if preparation leaves assets unavailable.

- [ ] **Step 4: Verify test passes**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_backtest_run_api.py -q`
Expected: PASS.

### Task 4: Static Frontend Input Update

**Files:**
- Modify: `app/web/static/index.html`
- Modify: `app/web/static/app.js`
- Modify: `tests/test_static_frontend.py`

**Interfaces:**
- Produces: form input default `000001`.
- Produces: JS request payload with `asset_type="stock"` and normalized code suffix.

- [ ] **Step 1: Write failing frontend contract tests**

Assert the HTML no longer says `日线 / 单资产` or defaults to `stock:000001.SZ`, and JS contains stock-code normalization.

- [ ] **Step 2: Verify tests fail**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_static_frontend.py -q`
Expected: FAIL because frontend still uses `stock:000001.SZ`.

- [ ] **Step 3: Implement frontend changes**

Update default input to `000001`, error text to “股票代码格式应为 002074 或 002074.SZ”, and build request scope with normalized code.

- [ ] **Step 4: Verify tests pass**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_static_frontend.py -q`
Expected: PASS.

### Task 5: Full Verification, Log, Commit

**Files:**
- Modify: `docs/development-log.md`

**Interfaces:**
- Produces: development log entry for Phase A.

- [ ] **Step 1: Run full tests**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q`
Expected: all tests pass.

- [ ] **Step 2: Run ruff**

Run: `.\.venv\Scripts\python.exe -m ruff check --no-cache .`
Expected: all checks pass.

- [ ] **Step 3: Update development log**

Record completed Phase A changes, verification commands, and current computer.

- [ ] **Step 4: Commit**

```bash
git add app tests docs
git commit -m "实现阶段A输入规范化与数据准备"
```

## Self-Review

- Spec coverage: covers input normalization, automatic data preparation, frontend input update, and API behavior. Multi-stock portfolio backtesting is excluded because it belongs to later phases.
- Placeholder scan: no TODO/TBD placeholders.
- Type consistency: `AssetRef`, `MarketScope`, `DataPreparationService`, and `PreparedAsset` are used consistently across tasks.
