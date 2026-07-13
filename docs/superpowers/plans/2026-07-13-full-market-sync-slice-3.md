# Full Market Sync Slice 3 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Implement the CLI-driven full-market A-share batch sync loop for daily bars and daily basic ranges, using the already-built calendar, normalize/schema, parquet bulk upsert, manifest, and sync run store components.

**Architecture:** `FullMarketSyncService` is the orchestration layer. It reads trade dates from `TradingCalendarService`, fetches full-market daily or daily basic snapshots by `trade_date`, normalizes and validates data, writes canonical parquet via `MarketDataStore`, updates `DataManifestService` in batch, and persists a final `SyncRunRecord`. CLI commands expose dry-run and execute paths; no web long-running sync is added in this slice.

**Tech Stack:** Python 3.10, Click CLI, pandas, pytest, ruff, local parquet, JSON sync records.

## Global Constraints

- Current machine must be confirmed before development.
- Work in `D:\Desktop\quant-backtest-web`.
- Use TDD: every production behavior starts with a failing test.
- Do not add a web full-market sync button or API in this slice.
- Do not introduce Celery, Redis, database migrations, or background queues.
- Parquet remains the source of truth; manifest is a derived index.
- Provider fetches full-market snapshots by `trade_date`; filtering is local.

---

### Task 1: FullMarketSyncService Execute Path

**Files:**
- Create: `app/data/sync/full_market.py`
- Test: `tests/test_full_market_sync.py`

**Interfaces:**
- Consumes: `TradingCalendarService.trade_dates(start_date, end_date) -> list[str]`
- Consumes: `provider.fetch_daily_by_trade_date(trade_date="20260102") -> pd.DataFrame`
- Consumes: `provider.fetch_daily_basic_by_trade_date(trade_date="20260102") -> pd.DataFrame`
- Consumes: `normalize_daily_bars(data)`, `normalize_daily_basic(data)`
- Consumes: `validate_daily(data)`, `validate_daily_basic(data)`
- Consumes: `MarketDataStore.bulk_upsert_daily_bars(data)`, `MarketDataStore.bulk_upsert_daily_basic(data)`
- Consumes: `DataManifestService.begin_batch()`
- Consumes: `SyncRunStore.save(record)`
- Produces: `FullMarketSyncService.sync_daily(request: FullMarketDailySyncRequest) -> FullMarketSyncResult`
- Produces: `FullMarketSyncService.sync_daily_basic(request: FullMarketDailyBasicSyncRequest) -> FullMarketSyncResult`
- Produces: dataclasses `FullMarketDailySyncRequest`, `FullMarketDailyBasicSyncRequest`, `FullMarketSyncResult`

- [x] **Step 1: Write failing tests for daily sync by trade date**

Add this test shape to `tests/test_full_market_sync.py`:

```python
def test_full_market_daily_sync_fetches_by_trade_date_and_updates_manifest_and_run_store(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    _write_calendar(store, ["20260102", "20260105"])
    provider = FakeFullMarketProvider()

    result = FullMarketSyncService(provider=provider, store=store).sync_daily(
        FullMarketDailySyncRequest(start_date="20260102", end_date="20260105", sleep_seconds=0)
    )

    assert provider.daily_calls == ["20260102", "20260105"]
    assert result.dataset == "stock.daily"
    assert result.requested_count == 2
    assert result.row_count == 4
    assert result.success_count == 2
    assert store.has_daily_bars("stock", "000001.SZ")
    assert store.has_daily_bars("stock", "600000.SH")
    manifest = DataManifestService(store).load()
    assert manifest.assets["000001.SZ"]["daily"].first == "20260102"
    assert SyncRunStore(tmp_path).list()[0].dataset == "stock.daily"
```

- [x] **Step 2: Run the test to verify RED**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_full_market_sync.py::test_full_market_daily_sync_fetches_by_trade_date_and_updates_manifest_and_run_store -p no:cacheprovider
```

Expected: FAIL because `app.data.sync.full_market` does not exist.

- [x] **Step 3: Write failing tests for daily basic range sync**

Add:

```python
def test_full_market_daily_basic_range_sync_writes_all_trade_dates(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    _write_calendar(store, ["20260102", "20260105"])
    provider = FakeFullMarketProvider()

    result = FullMarketSyncService(provider=provider, store=store).sync_daily_basic(
        FullMarketDailyBasicSyncRequest(start_date="20260102", end_date="20260105", sleep_seconds=0)
    )

    assert provider.daily_basic_calls == ["20260102", "20260105"]
    assert result.dataset == "stock.daily_basic"
    assert result.row_count == 4
    assert store.has_daily_basic("000001.SZ")
    assert store.has_daily_basic("600000.SH")
    manifest = DataManifestService(store).load()
    assert manifest.assets["600000.SH"]["daily_basic"].last == "20260105"
```

- [x] **Step 4: Implement minimal service**

Create `app/data/sync/full_market.py` with:

```python
@dataclass(frozen=True)
class FullMarketDailySyncRequest:
    start_date: str
    end_date: str
    skip_existing: bool = True
    coverage_mode: str = "range"
    continue_on_error: bool = True
    sleep_seconds: float = 0.2

@dataclass(frozen=True)
class FullMarketDailyBasicSyncRequest:
    start_date: str
    end_date: str
    skip_existing: bool = True
    coverage_mode: str = "range"
    continue_on_error: bool = True
    sleep_seconds: float = 0.2

@dataclass(frozen=True)
class FullMarketSyncResult:
    dataset: str
    start_date: str
    end_date: str
    requested_count: int
    row_count: int
    success_count: int
    skipped_count: int
    empty_count: int
    failed_count: int
    errors: list[dict[str, str]]
    warnings: list[str]
    sync_id: str

    def to_dict(self) -> dict[str, object]:
        return {
            "dataset": self.dataset,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "requested_count": self.requested_count,
            "row_count": self.row_count,
            "success_count": self.success_count,
            "skipped_count": self.skipped_count,
            "empty_count": self.empty_count,
            "failed_count": self.failed_count,
            "errors": self.errors,
            "warnings": self.warnings,
            "sync_id": self.sync_id,
        }
```

Implement `FullMarketSyncService` with constructor:

```python
def __init__(self, provider: object, store: MarketDataStore) -> None:
    self.provider = provider
    self.store = store
    self.calendar = TradingCalendarService(store)
    self.manifest = DataManifestService(store)
    self.run_store = SyncRunStore(store.base_dir)
```

Daily execution loop:

```python
for trade_date in self.calendar.trade_dates(request.start_date, request.end_date):
    raw = self.provider.fetch_daily_by_trade_date(trade_date=trade_date)
    if raw.empty:
        empty_count += 1
        continue
    canonical = validate_daily(normalize_daily_bars(raw))
    write_result = self.store.bulk_upsert_daily_bars(canonical)
    row_count += write_result.rows
    success_count += 1
    for path in write_result.paths:
        code = path.parent.name.removeprefix("code=")
        manifest_batch.update_asset_dataset(code, "daily", path)
```

Daily basic execution loop uses `fetch_daily_basic_by_trade_date()`, `normalize_daily_basic()`, `validate_daily_basic()`, and `bulk_upsert_daily_basic()`.

At the end, commit manifest batch, create a `SyncRunRecord`, and save it.

- [x] **Step 5: Run service tests to verify GREEN**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_full_market_sync.py -p no:cacheprovider
```

Expected: all tests in `tests/test_full_market_sync.py` pass.

### Task 2: Dry-Run Estimation

**Files:**
- Modify: `app/data/sync/full_market.py`
- Test: `tests/test_full_market_sync.py`

**Interfaces:**
- Produces: `FullMarketSyncService.dry_run_daily(request: FullMarketDailySyncRequest) -> dict[str, object]`
- Produces: `FullMarketSyncService.dry_run_daily_basic(request: FullMarketDailyBasicSyncRequest) -> dict[str, object]`

- [x] **Step 1: Write failing dry-run test**

Add:

```python
def test_full_market_daily_dry_run_does_not_call_provider_or_write_files(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    _write_calendar(store, ["20260102", "20260105"])
    provider = FakeFullMarketProvider()

    payload = FullMarketSyncService(provider=provider, store=store).dry_run_daily(
        FullMarketDailySyncRequest(start_date="20260102", end_date="20260105")
    )

    assert payload["dataset"] == "stock.daily"
    assert payload["mode"] == "dry_run"
    assert payload["trade_day_count"] == 2
    assert payload["estimate"]["request_count"] == 2
    assert payload["estimate"]["estimated_storage_mb"] > 0
    assert provider.daily_calls == []
    assert not (tmp_path / "manifest.json").exists()
```

- [x] **Step 2: Run dry-run test to verify RED**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_full_market_sync.py::test_full_market_daily_dry_run_does_not_call_provider_or_write_files -p no:cacheprovider
```

Expected: FAIL because dry-run method is missing.

- [x] **Step 3: Implement dry-run methods**

Estimate:

```python
trade_day_count = len(self.calendar.trade_dates(request.start_date, request.end_date))
max_expected_rows = trade_day_count * 6000
estimated_storage_mb = round(max_expected_rows * 150 / 1024 / 1024, 2)
```

Return:

```python
{
    "dataset": "stock.daily",
    "mode": "dry_run",
    "start_date": request.start_date,
    "end_date": request.end_date,
    "trade_day_count": trade_day_count,
    "estimate": {
        "request_count": trade_day_count,
        "max_expected_rows": max_expected_rows,
        "estimated_storage_mb": estimated_storage_mb,
    },
}
```

Daily basic uses dataset `stock.daily_basic` and the same count formula.

- [x] **Step 4: Run dry-run and full service tests**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_full_market_sync.py -p no:cacheprovider
```

Expected: all tests pass.

### Task 3: CLI Commands

**Files:**
- Modify: `app/cli.py`
- Test: `tests/test_data_cli.py`

**Interfaces:**
- Consumes: `FullMarketSyncService.sync_daily()`
- Consumes: `FullMarketSyncService.sync_daily_basic()`
- Consumes: `FullMarketSyncService.dry_run_daily()`
- Consumes: `FullMarketSyncService.dry_run_daily_basic()`
- Produces CLI: `python -m app.cli data sync-full-market-daily --start-date YYYYMMDD --end-date YYYYMMDD [--dry-run]`
- Produces CLI: `python -m app.cli data sync-daily-basic-range --start-date YYYYMMDD --end-date YYYYMMDD [--dry-run]`

- [x] **Step 1: Write failing CLI dry-run test**

Add:

```python
def test_cli_sync_full_market_daily_dry_run_outputs_json_without_provider_calls(tmp_path, monkeypatch) -> None:
    store = MarketDataStore(tmp_path)
    _write_calendar(store, ["20260102", "20260105"])
    provider = FakeFullMarketCliProvider()
    monkeypatch.setattr(cli_module, "_provider_and_store", lambda: (provider, store))

    result = CliRunner().invoke(
        cli,
        ["data", "sync-full-market-daily", "--start-date", "20260102", "--end-date", "20260105", "--dry-run"],
    )

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload["mode"] == "dry_run"
    assert payload["estimate"]["request_count"] == 2
    assert provider.daily_calls == []
```

- [x] **Step 2: Write failing CLI execute tests**

Add:

```python
def test_cli_sync_daily_basic_range_executes_and_writes_sync_record(tmp_path, monkeypatch) -> None:
    store = MarketDataStore(tmp_path)
    _write_calendar(store, ["20260102", "20260105"])
    provider = FakeFullMarketCliProvider()
    monkeypatch.setattr(cli_module, "_provider_and_store", lambda: (provider, store))

    result = CliRunner().invoke(
        cli,
        ["data", "sync-daily-basic-range", "--start-date", "20260102", "--end-date", "20260105", "--sleep-seconds", "0"],
    )

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload["dataset"] == "stock.daily_basic"
    assert payload["row_count"] == 4
    assert SyncRunStore(tmp_path).list()[0].dataset == "stock.daily_basic"
```

- [x] **Step 3: Run CLI tests to verify RED**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_data_cli.py::test_cli_sync_full_market_daily_dry_run_outputs_json_without_provider_calls tests\test_data_cli.py::test_cli_sync_daily_basic_range_executes_and_writes_sync_record -p no:cacheprovider
```

Expected: FAIL because CLI commands do not exist.

- [x] **Step 4: Implement CLI commands**

In `app/cli.py`, import:

```python
from app.data.sync.full_market import (
    FullMarketDailyBasicSyncRequest,
    FullMarketDailySyncRequest,
    FullMarketSyncService,
)
```

Add:

```python
@data.command("sync-full-market-daily")
@click.option("--start-date", required=True)
@click.option("--end-date", required=True)
@click.option("--dry-run", is_flag=True)
@click.option("--skip-existing/--no-skip-existing", default=True, show_default=True)
@click.option("--coverage-mode", type=click.Choice(["range", "strict-count", "strict-exact"]), default="range", show_default=True)
@click.option("--continue-on-error/--fail-fast", default=True, show_default=True)
@click.option("--sleep-seconds", default=0.2, show_default=True, type=float)
def sync_full_market_daily_command(
    start_date: str,
    end_date: str,
    dry_run: bool,
    skip_existing: bool,
    coverage_mode: str,
    continue_on_error: bool,
    sleep_seconds: float,
) -> None:
    provider, store = _provider_and_store()
    service = FullMarketSyncService(provider=provider, store=store)
    request = FullMarketDailySyncRequest(
        start_date=start_date,
        end_date=end_date,
        skip_existing=skip_existing,
        coverage_mode=coverage_mode.replace("-", "_"),
        continue_on_error=continue_on_error,
        sleep_seconds=sleep_seconds,
    )
    _echo_records(service.dry_run_daily(request) if dry_run else service.sync_daily(request).to_dict())
```

Add equivalent `sync-daily-basic-range` command:

```python
@data.command("sync-daily-basic-range")
@click.option("--start-date", required=True)
@click.option("--end-date", required=True)
@click.option("--dry-run", is_flag=True)
@click.option("--skip-existing/--no-skip-existing", default=True, show_default=True)
@click.option("--coverage-mode", type=click.Choice(["range", "strict-count", "strict-exact"]), default="range", show_default=True)
@click.option("--continue-on-error/--fail-fast", default=True, show_default=True)
@click.option("--sleep-seconds", default=0.2, show_default=True, type=float)
def sync_daily_basic_range_command(
    start_date: str,
    end_date: str,
    dry_run: bool,
    skip_existing: bool,
    coverage_mode: str,
    continue_on_error: bool,
    sleep_seconds: float,
) -> None:
    provider, store = _provider_and_store()
    service = FullMarketSyncService(provider=provider, store=store)
    request = FullMarketDailyBasicSyncRequest(
        start_date=start_date,
        end_date=end_date,
        skip_existing=skip_existing,
        coverage_mode=coverage_mode.replace("-", "_"),
        continue_on_error=continue_on_error,
        sleep_seconds=sleep_seconds,
    )
    _echo_records(service.dry_run_daily_basic(request) if dry_run else service.sync_daily_basic(request).to_dict())
```

- [x] **Step 5: Run CLI tests to verify GREEN**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_data_cli.py -p no:cacheprovider
```

Expected: all data CLI tests pass.

### Task 4: Verification, Development Log, Commit, Push

**Files:**
- Modify: `docs/development-log.md`
- Modify: `docs/superpowers/plans/2026-07-13-full-market-sync-slice-3.md`

**Interfaces:**
- Consumes: completed Tasks 1-3.

- [x] **Step 1: Run targeted sync tests**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_full_market_sync.py tests\test_data_cli.py -p no:cacheprovider
```

Expected: all selected tests pass.

- [x] **Step 2: Run full pytest**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
```

Expected: all tests pass. Existing Starlette/httpx deprecation warning is acceptable.

- [x] **Step 3: Run ruff**

Run:

```powershell
.\.venv\Scripts\python.exe -m ruff check --no-cache
```

Expected: `All checks passed!`

- [x] **Step 4: Update development log**

Add a 2026-07-13 entry line under the existing computer A section:

```text
- 按 Slice 3 plan 实现全市场批量同步 CLI：新增 FullMarketSyncService、日线全市场按交易日同步、daily basic 区间同步、dry-run 估算、同步记录落盘和 manifest batch 更新。
```

Also add modified file bullets for:

```text
- `app/data/sync/full_market.py`
- `app/cli.py`
- `tests/test_full_market_sync.py`
- `tests/test_data_cli.py`
- `docs/superpowers/plans/2026-07-13-full-market-sync-slice-3.md`
```

Record exact verification commands and pass counts from this run.

- [x] **Step 5: Mark this plan complete**

Update this file so all completed task checkboxes are `[x]`.

- [x] **Step 6: Commit and push**

Run:

```powershell
git -c safe.directory=D:/Desktop/quant-backtest-web add app/data/sync/full_market.py app/cli.py tests/test_full_market_sync.py tests/test_data_cli.py docs/development-log.md docs/superpowers/plans/2026-07-13-full-market-sync-slice-3.md
git -c safe.directory=D:/Desktop/quant-backtest-web commit -m "实现全市场批量同步CLI"
git -c safe.directory=D:/Desktop/quant-backtest-web push
```

Expected: commit created and pushed to `origin/main`.
