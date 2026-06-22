from __future__ import annotations

import json
from collections.abc import Callable

import click

from app.core.config import get_settings
from app.data.providers.tushare_provider import TushareProvider
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import AssetType
from app.data.storage.parquet_store import MarketDataStore
from app.data.sync.market_data import (
    sync_index_daily,
    sync_sector_daily,
    sync_stock_basic,
    sync_stock_daily,
    sync_trade_calendar,
)
from app.data.sync.market_data import SyncResult


@click.group()
def cli() -> None:
    """Quant backtest development commands."""


@cli.group()
def data() -> None:
    """Manage local market data."""


@data.command("status")
def data_status() -> None:
    settings = get_settings()
    store = MarketDataStore(settings.paths.data_dir)
    click.echo(
        json.dumps(
            {
                "data_dir": settings.paths.data_dir.as_posix(),
                "stock_basic": store.has_stock_basic(),
                "trade_calendar_sse": store.has_trade_calendar("SSE"),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


@data.command("sync-stock-basic")
def sync_stock_basic_command() -> None:
    settings = get_settings()
    provider = TushareProvider(settings.tushare.token)
    store = MarketDataStore(settings.paths.data_dir)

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
    settings = get_settings()
    provider = TushareProvider(settings.tushare.token)
    store = MarketDataStore(settings.paths.data_dir)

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
    settings = get_settings()
    provider = TushareProvider(settings.tushare.token)
    store = MarketDataStore(settings.paths.data_dir)

    _run_sync(
        lambda: sync_stock_daily(
            provider,
            store,
            ts_code=ts_code,
            start_date=start_date,
            end_date=end_date,
        )
    )


@data.command("sync-index-daily")
@click.argument("index_code")
@click.option("--start-date", default=None, help="Start date in YYYYMMDD format.")
@click.option("--end-date", default=None, help="End date in YYYYMMDD format.")
def sync_index_daily_command(
    index_code: str,
    start_date: str | None,
    end_date: str | None,
) -> None:
    settings = get_settings()
    provider = TushareProvider(settings.tushare.token)
    store = MarketDataStore(settings.paths.data_dir)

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
    settings = get_settings()
    provider = TushareProvider(settings.tushare.token)
    store = MarketDataStore(settings.paths.data_dir)

    _run_sync(
        lambda: sync_sector_daily(
            provider,
            store,
            sector_code=sector_code,
            start_date=start_date,
            end_date=end_date,
        )
    )


@data.command("history")
@click.argument("asset_type", type=click.Choice(["stock", "index", "sector"]))
@click.argument("code")
@click.option("--start-date", default=None, help="Start date in YYYYMMDD format.")
@click.option("--end-date", default=None, help="End date in YYYYMMDD format.")
@click.option("--limit", default=10, show_default=True)
def history_command(
    asset_type: AssetType,
    code: str,
    start_date: str | None,
    end_date: str | None,
    limit: int,
) -> None:
    settings = get_settings()
    store = MarketDataStore(settings.paths.data_dir)
    data_frame = DuckDBMarketData(store).history(
        asset_type=asset_type,
        code=code,
        start_date=start_date,
        end_date=end_date,
    )

    click.echo(
        json.dumps(
            data_frame.head(limit).to_dict("records"),
            ensure_ascii=False,
            indent=2,
            default=str,
        )
    )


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
