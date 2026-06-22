from __future__ import annotations

import json

import click

from app.core.config import get_settings
from app.data.providers.tushare_provider import TushareProvider
from app.data.storage.parquet_store import MarketDataStore
from app.data.sync.market_data import sync_stock_basic, sync_trade_calendar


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

    result = sync_stock_basic(provider, store)
    click.echo(f"Synced {result.dataset}: {result.rows} rows -> {result.path}")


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

    result = sync_trade_calendar(
        provider,
        store,
        exchange=exchange,
        start_date=start_date,
        end_date=end_date,
    )
    click.echo(f"Synced {result.dataset}: {result.rows} rows -> {result.path}")


if __name__ == "__main__":
    cli()
