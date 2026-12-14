from __future__ import annotations

import json
from collections.abc import Callable

import click

from app.backtest.commands import ExecutionError, RunCommand
from app.backtest.execution import BacktestExecutionService
from app.backtest.runs import BacktestRunStore
from app.core.config import get_settings
from app.data.availability import DataAvailabilityService
from app.data.coverage import DataCoverageService
from app.data.maintenance import MaintenanceRequest, run_maintenance
from app.data.providers.tushare_provider import TushareProvider
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.data.sync.full_market import (
    FullMarketDailyBasicSyncRequest,
    FullMarketDailySyncRequest,
    FullMarketSyncService,
)
from app.data.sync.market_data import (
    SyncResult,
    sync_daily_basic_by_trade_date,
    sync_index_daily,
    sync_sector_daily,
    sync_stock_basic,
    sync_stock_daily_basic,
    sync_stock_daily,
    sync_trade_calendar,
)
from app.data.sync.scope_sync import ScopeSyncService
from app.market.history import MarketHistoryService
from app.market.scope import AdjustMode, AssetRef, AssetType, Frequency, MarketScope
from app.tasks.service import TaskService


@click.group()
def cli() -> None:
    """Quant backtest development commands."""


@cli.group()
def strategy() -> None:
    """Run local strategies."""


@cli.group()
def data() -> None:
    """Manage local market data."""


@cli.group()
def backtest() -> None:
    """Inspect persisted backtest runs."""


@backtest.command("list")
@click.option("--limit", default=100, show_default=True, type=int)
@click.option("--offset", default=0, show_default=True, type=int)
def backtest_list_command(limit: int, offset: int) -> None:
    """List persisted backtest run summaries."""
    _echo_records([item.to_dict() for item in _backtest_store().list(limit=limit, offset=offset)])


@backtest.command("show")
@click.argument("backtest_id")
def backtest_show_command(backtest_id: str) -> None:
    """Show a persisted backtest run."""
    try:
        record = _backtest_store().get(backtest_id)
    except FileNotFoundError as exc:
        raise click.ClickException(f"Backtest run not found: {backtest_id}") from exc
    _echo_records(record.to_dict())


@data.command("status")
def data_status() -> None:
    settings = get_settings()
    store = MarketDataStore(settings.paths.data_dir)
    coverage = DataCoverageService(store).stock_coverage()
    _echo_records(
        {
            "data_dir": settings.paths.data_dir.as_posix(),
            "stock_basic": coverage.stock_basic_exists,
            "trade_calendar_sse": coverage.trade_calendar_exists,
            "stock_basic_count": coverage.stock_basic_count,
            "daily_file_count": coverage.daily_file_count,
            "daily_basic_file_count": coverage.daily_basic_file_count,
            "daily_range_ready_count": coverage.daily_range_ready_count,
            "daily_basic_range_ready_count": coverage.daily_basic_range_ready_count,
            "daily_exact_date_ready_count": coverage.daily_exact_date_ready_count,
            "daily_basic_exact_date_ready_count": coverage.daily_basic_exact_date_ready_count,
            "daily_ready_ratio": coverage.daily_ready_ratio,
            "daily_basic_ready_ratio": coverage.daily_basic_ready_ratio,
            "daily_health": coverage.daily_health,
            "daily_basic_health": coverage.daily_basic_health,
            "start_date": coverage.start_date,
            "end_date": coverage.end_date,
            "trade_date": coverage.trade_date,
            "warnings": coverage.warnings,
        }
    )


@data.command("sync-stock-basic")
def sync_stock_basic_command() -> None:
    provider, store = _provider_and_store()
    _run_sync(lambda: sync_stock_basic(provider, store))


@data.command("sync-trade-cal")
@click.option("--exchange", default="SSE", show_default=True)
@click.option("--start-date", default=None, help="Start date in YYYYMMDD format.")
@click.option("--end-date", default=None, help="End date in YYYYMMDD format.")
def sync_trade_calendar_command(
    exchange: str,
    start_date: str | None,
    end_date: str | None,
) -> None:
    provider, store = _provider_and_store()
    _run_sync(
        lambda: sync_trade_calendar(
            provider,
            store,
            exchange=exchange,
            start_date=start_date,
            end_date=end_date,
        )
    )


@data.command("sync-stock-daily")
@click.argument("ts_code")
@click.option("--start-date", default=None, help="Start date in YYYYMMDD format.")
@click.option("--end-date", default=None, help="End date in YYYYMMDD format.")
def sync_stock_daily_command(
    ts_code: str,
    start_date: str | None,
    end_date: str | None,
) -> None:
    provider, store = _provider_and_store()
    _run_sync(
        lambda: sync_stock_daily(
            provider,
            store,
            ts_code=ts_code,
            start_date=start_date,
            end_date=end_date,
        )
    )


@data.command("sync-stock-daily-basic")
@click.argument("ts_code")
@click.option("--start-date", default=None, help="Start date in YYYYMMDD format.")
@click.option("--end-date", default=None, help="End date in YYYYMMDD format.")
def sync_stock_daily_basic_command(
    ts_code: str,
    start_date: str | None,
    end_date: str | None,
) -> None:
    provider, store = _provider_and_store()
    _run_sync(
        lambda: sync_stock_daily_basic(
            provider,
            store,
            ts_code=ts_code,
            start_date=start_date,
            end_date=end_date,
        )
    )


@data.command("sync-daily-basic-date")
@click.argument("trade_date")
def sync_daily_basic_by_trade_date_command(trade_date: str) -> None:
    settings = get_settings()
    provider, store = _provider_and_store()
    result = run_maintenance(
        settings,
        MaintenanceRequest(
            kind="daily",
            workflow="daily_basic_date",
            options={"trade_date": trade_date},
        ),
        provider=provider,
        store=store,
    )
    if result.status != "success":
        raise click.ClickException("daily-basic date sync failed")
    _echo_sync_result(result.legacy_payload)


@data.command("sync-full-market-daily")
@click.option("--start-date", required=True, help="Start date in YYYYMMDD format.")
@click.option("--end-date", required=True, help="End date in YYYYMMDD format.")
@click.option("--dry-run", is_flag=True)
@click.option("--skip-existing/--no-skip-existing", default=True, show_default=True)
@click.option(
    "--coverage-mode",
    type=click.Choice(["range", "strict-count", "strict-exact"]),
    default="range",
    show_default=True,
)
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
    if dry_run:
        _echo_records(service.dry_run_daily(request))
    else:
        settings = get_settings()
        maintenance = run_maintenance(
            settings,
            MaintenanceRequest(
                kind="full_history",
                workflow="full_market",
                options={
                    "dataset": "daily",
                    "start_date": start_date,
                    "end_date": end_date,
                    "skip_existing": skip_existing,
                    "coverage_mode": coverage_mode.replace("-", "_"),
                    "continue_on_error": continue_on_error,
                    "sleep_seconds": sleep_seconds,
                },
            ),
            provider=provider,
            store=store,
        )
        _echo_records(maintenance.legacy_payload.to_dict())


@data.command("sync-daily-basic-range")
@click.option("--start-date", required=True, help="Start date in YYYYMMDD format.")
@click.option("--end-date", required=True, help="End date in YYYYMMDD format.")
@click.option("--dry-run", is_flag=True)
@click.option("--skip-existing/--no-skip-existing", default=True, show_default=True)
@click.option(
    "--coverage-mode",
    type=click.Choice(["range", "strict-count", "strict-exact"]),
    default="range",
    show_default=True,
)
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
    if dry_run:
        _echo_records(service.dry_run_daily_basic(request))
    else:
        settings = get_settings()
        maintenance = run_maintenance(
            settings,
            MaintenanceRequest(
                kind="full_history",
                workflow="full_market",
                options={
                    "dataset": "daily_basic",
                    "start_date": start_date,
                    "end_date": end_date,
                    "skip_existing": skip_existing,
                    "coverage_mode": coverage_mode.replace("-", "_"),
                    "continue_on_error": continue_on_error,
                    "sleep_seconds": sleep_seconds,
                },
            ),
            provider=provider,
            store=store,
        )
        _echo_records(maintenance.legacy_payload.to_dict())


@data.command("sync-index-daily")
@click.argument("index_code")
@click.option("--start-date", default=None, help="Start date in YYYYMMDD format.")
@click.option("--end-date", default=None, help="End date in YYYYMMDD format.")
def sync_index_daily_command(
    index_code: str,
    start_date: str | None,
    end_date: str | None,
) -> None:
    provider, store = _provider_and_store()
    _run_sync(
        lambda: sync_index_daily(
            provider,
            store,
            index_code=index_code,
            start_date=start_date,
            end_date=end_date,
        )
    )


@data.command("sync-sector-daily")
@click.argument("sector_code")
@click.option("--start-date", default=None, help="Start date in YYYYMMDD format.")
@click.option("--end-date", default=None, help="End date in YYYYMMDD format.")
def sync_sector_daily_command(
    sector_code: str,
    start_date: str | None,
    end_date: str | None,
) -> None:
    provider, store = _provider_and_store()
    _run_sync(
        lambda: sync_sector_daily(
            provider,
            store,
            sector_code=sector_code,
            start_date=start_date,
            end_date=end_date,
        )
    )


def _scope_options(func):
    func = click.option(
        "--adjust",
        type=click.Choice([item.value for item in AdjustMode]),
        default=AdjustMode.NONE.value,
        show_default=True,
    )(func)
    func = click.option(
        "--frequency",
        type=click.Choice([item.value for item in Frequency]),
        default=Frequency.DAILY.value,
        show_default=True,
    )(func)
    func = click.option("--end-date", default=None, help="End date in YYYYMMDD format.")(func)
    func = click.option("--start-date", default=None, help="Start date in YYYYMMDD format.")(func)
    func = click.option(
        "--asset",
        "assets",
        multiple=True,
        required=True,
        help="Asset in '<asset_type>:<code>' format, for example stock:000001.SZ.",
    )(func)
    return func


@strategy.command("run")
@click.argument("strategy_name")
@_scope_options
def strategy_run_command(
    strategy_name: str,
    assets: tuple[str, ...],
    start_date: str | None,
    end_date: str | None,
    frequency: str,
    adjust: str,
) -> None:
    settings = get_settings()
    scope = _build_scope(
        assets=assets,
        start_date=start_date,
        end_date=end_date,
        frequency=frequency,
        adjust=adjust,
    )
    try:
        outcome = BacktestExecutionService(
            settings,
            TaskService(settings.paths.result_dir),
        ).run(
            RunCommand(
                entry="legacy_cli",
                payload={
                    "strategy_name": strategy_name,
                    "scope": scope.model_dump(mode="json"),
                },
            )
        )
    except ExecutionError as exc:
        detail = exc.response_body.get("detail") or str(exc)
        raise click.ClickException(str(detail)) from exc

    if outcome.backtest_id is None:
        raise click.ClickException("Backtest run was not persisted")
    _echo_records({"backtest_id": outcome.backtest_id, **outcome.payload})

@data.command("history")
@click.argument("asset_type", type=click.Choice([item.value for item in AssetType]))
@click.argument("code")
@click.option("--start-date", default=None, help="Start date in YYYYMMDD format.")
@click.option("--end-date", default=None, help="End date in YYYYMMDD format.")
@click.option("--limit", default=10, show_default=True)
def history_command(
    asset_type: str,
    code: str,
    start_date: str | None,
    end_date: str | None,
    limit: int,
) -> None:
    store = _store()
    data_frame = DuckDBMarketData(store).history(
        asset_type=AssetType(asset_type),
        code=code,
        start_date=start_date,
        end_date=end_date,
    )

    _echo_records(data_frame.head(limit).to_dict("records"))


@data.command("history-query")
@_scope_options
@click.option("--limit", default=10, show_default=True)
def history_query_command(
    assets: tuple[str, ...],
    start_date: str | None,
    end_date: str | None,
    frequency: str,
    adjust: str,
    limit: int,
) -> None:
    scope = _build_scope(
        assets=assets,
        start_date=start_date,
        end_date=end_date,
        frequency=frequency,
        adjust=adjust,
    )
    result = MarketHistoryService(DuckDBMarketData(_store())).query(scope)

    _echo_records(
        {
            asset_key: data_frame.head(limit).to_dict("records")
            for asset_key, data_frame in result.items()
        }
    )


@data.command("availability")
@_scope_options
def availability_command(
    assets: tuple[str, ...],
    start_date: str | None,
    end_date: str | None,
    frequency: str,
    adjust: str,
) -> None:
    scope = _build_scope(
        assets=assets,
        start_date=start_date,
        end_date=end_date,
        frequency=frequency,
        adjust=adjust,
    )
    result = DataAvailabilityService(DuckDBMarketData(_store())).check(scope)
    _echo_records({asset_key: item.model_dump(mode="json") for asset_key, item in result.items()})


@data.command("ensure-scope")
@_scope_options
def ensure_scope_command(
    assets: tuple[str, ...],
    start_date: str | None,
    end_date: str | None,
    frequency: str,
    adjust: str,
) -> None:
    scope = _build_scope(
        assets=assets,
        start_date=start_date,
        end_date=end_date,
        frequency=frequency,
        adjust=adjust,
    )
    settings = get_settings()
    provider, store = _provider_and_store()
    result = run_maintenance(
        settings,
        MaintenanceRequest(
            kind="ensure_scope",
            workflow="ensure_scope",
            scope=scope.model_dump(mode="json"),
        ),
        provider=provider,
        store=store,
    )
    if any(error["code"] != "range_not_covered" for error in result.errors):
        raise click.ClickException("scope data preparation failed")
    _echo_records({
        asset_key: item.model_dump(mode="json")
        for asset_key, item in (result.legacy_payload or {}).items()
    })


def _build_scope(
    *,
    assets: tuple[str, ...],
    start_date: str | None,
    end_date: str | None,
    frequency: str,
    adjust: str,
) -> MarketScope:
    try:
        asset_refs = [AssetRef.parse(asset) for asset in assets]
        return MarketScope(
            assets=asset_refs,
            start_date=start_date,
            end_date=end_date,
            frequency=Frequency(frequency),
            adjust=AdjustMode(adjust),
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc


def _provider_and_store() -> tuple[TushareProvider, MarketDataStore]:
    settings = get_settings()
    return TushareProvider(settings.tushare.token), MarketDataStore(settings.paths.data_dir)


def _store() -> MarketDataStore:
    return MarketDataStore(get_settings().paths.data_dir)


def _backtest_store() -> BacktestRunStore:
    return BacktestRunStore(get_settings().paths.result_dir)


def _echo_records(records: object) -> None:
    click.echo(json.dumps(records, ensure_ascii=False, indent=2, default=str))


def _echo_sync_result(result: SyncResult) -> None:
    click.echo(f"Synced {result.dataset}: {result.rows} rows -> {result.path}")


def _run_sync(sync_call: Callable[[], SyncResult]) -> None:
    try:
        result = sync_call()
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc

    _echo_sync_result(result)


if __name__ == "__main__":
    cli()
