# Factor Screener Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the first backend foundation for factor-based stock screening so screener pages and portfolio strategies can share one UniverseService -> FactorRegistry -> FactorEngine -> ScreenerEngine flow.

**Architecture:** Add focused `app/universe` and `app/factors` modules, then refactor `ScreenerEngine` to consume `FactorResult` while preserving the existing `/screener/run` indicators contract. Portfolio strategy integration comes after the screener path is stable.

**Tech Stack:** Python 3.10, FastAPI, Pydantic v2, pandas, pytest, existing parquet/DuckDB market data storage.

## Global Constraints

- Current computer must be confirmed before development; current host is `LAPTOP-58T6KUHO` (电脑A).
- Work in `D:\Desktop\quant-backtest-web`.
- Keep existing `indicators` request compatibility until callers migrate to `factors`.
- First phase is daily A-share only.
- API/因子层统一单位：`volume=股`、`amount=元`、`pct_chg/return_pct=小数收益率`。
- `all_a.local_data_only=true` in phase one; do not auto-sync full-market historical bars inside screener or backtest requests.
- `total_mv` and `circ_mv` are registered as `unavailable` until daily basic data is configured.
- TDD is required: write failing tests first, verify failure, then implement minimal production code.

---

## File Structure

- Create `app/factors/models.py`: factor request/result/definition types and field value normalization contract.
- Create `app/factors/registry.py`: registry lookup, parameter defaults, unavailable-factor rejection, output-field planning.
- Create `app/factors/engine.py`: default base market fields, market/window/indicator factor calculations, warnings.
- Create `app/universe/models.py`: `UniverseDefinition` and `UniverseResult`.
- Create `app/universe/service.py`: manual/all A universe resolution with stock_basic and local data checks.
- Modify `app/screener/models.py`: accept `factors` beside legacy `indicators`, expand universe model.
- Modify `app/screener/engine.py`: consume `UniverseResult` and `FactorEngine`, preserve existing candidate format.
- Modify `app/api/routes/screener.py`: support manual/all A through services and add `/factors/preview`.
- Modify `app/portfolio_strategies/base.py`: add `factor_requests` to strategy snapshots after screener path works.
- Tests: add `tests/test_factor_registry.py`, `tests/test_universe_service.py`, `tests/test_factor_engine.py`; extend `tests/test_screener_engine.py`, `tests/test_screener_api.py`, and `tests/test_portfolio_strategies.py`.

---

### Task 1: Factor Registry

**Files:**
- Create: `app/factors/__init__.py`
- Create: `app/factors/models.py`
- Create: `app/factors/registry.py`
- Test: `tests/test_factor_registry.py`

**Interfaces:**
- Produces: `FactorRequest`, `FactorDefinition`, `FactorRegistry`, `get_factor_definition(factor_id: str) -> FactorDefinition`, `resolve_factor_request(request: FactorRequest) -> ResolvedFactorRequest`.
- Consumes: no new app code.

- [ ] **Step 1: Write failing tests**

```python
from __future__ import annotations

import pytest

from app.factors.models import FactorRequest
from app.factors.registry import get_factor_definition, resolve_factor_request


def test_registry_returns_avg_amount_definition() -> None:
    definition = get_factor_definition("avg_amount")

    assert definition.id == "avg_amount"
    assert definition.kind == "window"
    assert definition.default_params == {"window": 20}
    assert definition.required_bars == 20
    assert definition.status == "stable"


def test_unavailable_market_value_factor_is_rejected() -> None:
    with pytest.raises(ValueError, match="Factor total_mv is defined but unavailable"):
        resolve_factor_request(FactorRequest(id="total_mv", kind="static"))


def test_alias_prefixes_multi_output_indicator_fields() -> None:
    resolved = resolve_factor_request(FactorRequest(id="macd", kind="indicator", alias="fast"))

    assert resolved.output_fields == ["fast_dif", "fast_dea", "fast_macd"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_factor_registry.py -p no:cacheprovider`

Expected: FAIL with `ModuleNotFoundError: No module named 'app.factors'`.

- [ ] **Step 3: Implement minimal registry**

Create models and registry with built-in definitions for `amount`, `volume`, `pct_chg`, `return_pct`, `avg_amount`, `avg_volume`, `ma`, `macd`, `kdj`, `boll`, `total_mv`, and `circ_mv`.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_factor_registry.py -p no:cacheprovider`

Expected: `3 passed`.

---

### Task 2: Universe Service

**Files:**
- Create: `app/universe/__init__.py`
- Create: `app/universe/models.py`
- Create: `app/universe/service.py`
- Test: `tests/test_universe_service.py`

**Interfaces:**
- Consumes: `MarketDataStore.has_stock_basic()`, `MarketDataStore.has_daily_bars()`, `DuckDBMarketData.stock_basic()`.
- Produces: `UniverseDefinition`, `UniverseResult`, `UniverseService.resolve(universe: UniverseDefinition, trade_date: str) -> UniverseResult`.

- [ ] **Step 1: Write failing tests**

```python
from __future__ import annotations

import pandas as pd
import pytest

from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.universe.models import UniverseDefinition
from app.universe.service import UniverseService


def test_manual_universe_normalizes_codes(tmp_path) -> None:
    result = UniverseService(DuckDBMarketData(MarketDataStore(tmp_path))).resolve(
        UniverseDefinition(type="manual", codes=["000001", "600000.SH"]),
        trade_date="20260702",
    )

    assert [asset.code for asset in result.assets] == ["000001.SZ", "600000.SH"]
    assert result.raw_count == 2
    assert result.filtered_count == 2
    assert result.warnings == []


def test_all_a_requires_stock_basic(tmp_path) -> None:
    with pytest.raises(ValueError, match="stock_basic is missing"):
        UniverseService(DuckDBMarketData(MarketDataStore(tmp_path))).resolve(
            UniverseDefinition(type="all_a"),
            trade_date="20260702",
        )


def test_all_a_local_data_only_filters_to_existing_daily_files(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_stock_basic(
        pd.DataFrame(
            [
                {"ts_code": "000001.SZ", "industry": "银行", "market": "主板", "exchange": "SZSE"},
                {"ts_code": "600000.SH", "industry": "银行", "market": "主板", "exchange": "SSE"},
            ]
        )
    )
    store.write_daily_bars(
        pd.DataFrame([{"trade_date": "20260702", "close": 1.0}]),
        asset_type="stock",
        code="000001.SZ",
    )

    result = UniverseService(DuckDBMarketData(store)).resolve(
        UniverseDefinition(type="all_a", industries=["银行"], max_universe_size=10),
        trade_date="20260702",
    )

    assert [asset.code for asset in result.assets] == ["000001.SZ"]
    assert result.raw_count == 2
    assert result.filtered_count == 1
    assert result.warnings == ["Skipped 1 assets without local daily bars."]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_universe_service.py -p no:cacheprovider`

Expected: FAIL with `ModuleNotFoundError: No module named 'app.universe'`.

- [ ] **Step 3: Implement minimal universe service**

Use `AssetRef(asset_type=AssetType.STOCK, code=...)` for normalization. For `all_a`, read `stock_basic`, apply `industries`, `markets`, `exchanges`, then apply `local_data_only`, then enforce `max_universe_size`.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_universe_service.py -p no:cacheprovider`

Expected: `3 passed`.

---

### Task 3: Factor Engine Base, Window, and Indicator Factors

**Files:**
- Create: `app/factors/engine.py`
- Test: `tests/test_factor_engine.py`

**Interfaces:**
- Consumes: `FactorRequest`, `resolve_factor_request()`, existing `calculate_indicator()`.
- Produces: `FactorEngine.calculate(trade_date: str, assets: list[AssetRef], factor_requests: list[FactorRequest], market_data: dict[str, pd.DataFrame]) -> FactorResult`.

- [ ] **Step 1: Write failing tests**

```python
from __future__ import annotations

import math

import pandas as pd

from app.factors.engine import FactorEngine
from app.factors.models import FactorRequest
from app.market.scope import AssetRef, AssetType


def test_factor_engine_outputs_base_fields_with_normalized_units() -> None:
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001")

    result = FactorEngine().calculate(
        trade_date="20260703",
        assets=[asset],
        factor_requests=[],
        market_data={asset.key: _bars([10, 11, 12], amounts=[1, 2, 3], vols=[100, 200, 300])},
    )

    fields = result.rows[0].fields
    assert fields["close"] == 12.0
    assert fields["volume"] == 30000.0
    assert fields["amount"] == 3000.0
    assert fields["trade_date"] == "20260703"


def test_factor_engine_calculates_return_and_average_amount() -> None:
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001")

    result = FactorEngine().calculate(
        trade_date="20260703",
        assets=[asset],
        factor_requests=[
            FactorRequest(id="return_pct", kind="window", params={"window": 2}, alias="ret2"),
            FactorRequest(id="avg_amount", kind="window", params={"window": 2}, alias="avg_amount2"),
        ],
        market_data={asset.key: _bars([10, 11, 12], amounts=[1, 2, 3], vols=[100, 200, 300])},
    )

    fields = result.rows[0].fields
    assert fields["ret2"] == 0.2
    assert fields["avg_amount2"] == 2500.0


def test_factor_engine_converts_nan_to_none() -> None:
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001")

    result = FactorEngine().calculate(
        trade_date="20260703",
        assets=[asset],
        factor_requests=[],
        market_data={asset.key: _bars([10, 11, math.nan], amounts=[1, 2, 3], vols=[100, 200, 300])},
    )

    assert result.rows[0].fields["close"] is None


def _bars(closes: list[float], *, amounts: list[float], vols: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "trade_date": f"2026070{index}",
                "open": close,
                "high": close,
                "low": close,
                "close": close,
                "amount": amount,
                "vol": vol,
            }
            for index, (close, amount, vol) in enumerate(zip(closes, amounts, vols), start=1)
        ]
    )
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_factor_engine.py -p no:cacheprovider`

Expected: FAIL with `ModuleNotFoundError` or missing `FactorEngine`.

- [ ] **Step 3: Implement minimal FactorEngine**

Implement default base fields, unit normalization, `return_pct`, `avg_amount`, `avg_volume`, and indicator field extraction through existing indicator calculators.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_factor_engine.py -p no:cacheprovider`

Expected: all factor engine tests pass.

---

### Task 4: Refactor Screener Engine

**Files:**
- Modify: `app/screener/models.py`
- Modify: `app/screener/engine.py`
- Test: `tests/test_screener_engine.py`

**Interfaces:**
- Consumes: `UniverseResult`, `FactorRequest`, `FactorEngine`.
- Produces: existing `ScreenerResponse` with unchanged `results`, `candidate_count`, and `warnings`.

- [ ] **Step 1: Add failing compatibility tests**

Add one test proving legacy `indicators` requests still return `ma2/ma3`, and one test proving new `factors` requests can filter on `ret2`.

- [ ] **Step 2: Run targeted tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_screener_engine.py -p no:cacheprovider`

Expected: new `factors` test fails before refactor.

- [ ] **Step 3: Refactor engine**

Convert old `indicators` into indicator `FactorRequest`s when `factors` is empty, then call `FactorEngine`. Keep `_build_candidates()` and existing sort/filter behavior.

- [ ] **Step 4: Run targeted tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_screener_engine.py -p no:cacheprovider`

Expected: all screener engine tests pass.

---

### Task 5: API Integration and Factor Preview

**Files:**
- Modify: `app/api/routes/screener.py`
- Modify: `app/main.py` if a separate factors router is used
- Test: `tests/test_screener_api.py`

**Interfaces:**
- Produces: `POST /screener/run` with `factors` support and `POST /factors/preview` with `limit`, `returned_count`, `warnings`.

- [ ] **Step 1: Add failing API tests**

Add tests for `/screener/run` with `factors`, `/factors/preview` returning `returned_count`, and `all_a` reading local `stock_basic`.

- [ ] **Step 2: Run targeted tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_screener_api.py -p no:cacheprovider`

Expected: new endpoint tests fail.

- [ ] **Step 3: Implement route integration**

Use `UniverseService` to resolve assets, `MarketHistoryService` to query data, and `ScreenerEngine` / `FactorEngine` to build responses. Keep legacy `indicators` behavior and 400 JSON error style.

- [ ] **Step 4: Run targeted tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_screener_api.py -p no:cacheprovider`

Expected: all screener API tests pass.

---

### Task 6: Portfolio Strategy Factor Requests

**Files:**
- Modify: `app/portfolio_strategies/base.py`
- Modify: `app/portfolio_strategies/examples.py`
- Modify: `app/api/routes/portfolio_strategies.py`
- Test: `tests/test_portfolio_strategies.py`
- Test: `tests/test_portfolio_strategies_api.py`

**Interfaces:**
- Produces: `PortfolioStrategyDefinition.factor_requests: list[FactorRequest]`, snapshot field `factor_requests`, and daily selections with `selection_date` / `execution_date`.

- [ ] **Step 1: Add failing tests**

Add tests asserting strategy snapshots include `factor_requests`, old `indicators` remains accepted, and API results include daily selection dates.

- [ ] **Step 2: Run targeted tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_portfolio_strategies.py tests\test_portfolio_strategies_api.py -p no:cacheprovider`

Expected: new assertions fail before implementation.

- [ ] **Step 3: Implement factor request snapshot and route flow**

Keep `indicators` as backward-compatible field. New strategies should define `factor_requests`; execution converts legacy indicators only when needed.

- [ ] **Step 4: Run targeted tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests\test_portfolio_strategies.py tests\test_portfolio_strategies_api.py -p no:cacheprovider`

Expected: targeted portfolio strategy tests pass.

---

### Task 7: Final Verification and Commit

**Files:**
- Modify: `docs/development-log.md`

**Interfaces:**
- Produces: documented implementation progress and a pushed Git commit.

- [ ] **Step 1: Run full test suite**

Run: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider`

Expected: all tests pass.

- [ ] **Step 2: Run ruff**

Run: `.\.venv\Scripts\python.exe -m ruff check --no-cache`

Expected: `All checks passed!`

- [ ] **Step 3: Update development log**

Record completed tasks, exact verification output, and any intentional limitations.

- [ ] **Step 4: Commit and push**

```bash
git add app tests docs
git commit -m "实现因子选股底座第一阶段"
git push
```

Expected: GitHub `main` contains the implementation and development log.

