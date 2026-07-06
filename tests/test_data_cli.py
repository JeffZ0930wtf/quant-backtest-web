from __future__ import annotations

import json

import pandas as pd
from click.testing import CliRunner

import app.cli as cli_module
from app.cli import cli
from app.core.config import get_settings
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore


class FakeDailyBasicProvider:
    def fetch_stock_daily_basic(
        self,
        *,
        ts_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "ts_code": ts_code,
                    "trade_date": start_date or "20260102",
                    "total_mv": 1.5,
                    "circ_mv": 1.0,
                    "total_share": 2.0,
                }
            ]
        )

    def fetch_daily_basic_by_trade_date(
        self,
        *,
        trade_date: str,
    ) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "ts_code": "000001.SZ",
                    "trade_date": trade_date,
                    "total_mv": 1.5,
                    "circ_mv": 1.0,
                    "total_share": 2.0,
                },
                {
                    "ts_code": "600000.SH",
                    "trade_date": trade_date,
                    "total_mv": 2.5,
                    "circ_mv": 2.0,
                    "total_share": 3.0,
                },
            ]
        )


def test_cli_data_status_outputs_daily_basic_coverage(tmp_path, monkeypatch) -> None:
    store = MarketDataStore(tmp_path)
    store.write_stock_basic(pd.DataFrame([{"ts_code": "000001.SZ"}]))
    store.write_daily_bars(_bars("000001.SZ"), asset_type="stock", code="000001.SZ")
    store.write_daily_basic(
        pd.DataFrame([{"ts_code": "000001.SZ", "trade_date": "20260102", "total_mv": 100.0}]),
        code="000001.SZ",
    )
    monkeypatch.setenv("QUANT_DATA_DIR", tmp_path.as_posix())
    get_settings.cache_clear()

    result = CliRunner().invoke(cli, ["data", "status"])

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload["stock_basic_count"] == 1
    assert payload["daily_file_count"] == 1
    assert payload["daily_basic_file_count"] == 1
    assert payload["daily_range_ready_count"] is None
    assert payload["daily_basic_range_ready_count"] is None


def test_cli_sync_stock_daily_basic_writes_normalized_data(tmp_path, monkeypatch) -> None:
    store = MarketDataStore(tmp_path)
    monkeypatch.setattr(cli_module, "_provider_and_store", lambda: (FakeDailyBasicProvider(), store))

    result = CliRunner().invoke(
        cli,
        [
            "data",
            "sync-stock-daily-basic",
            "000001.SZ",
            "--start-date",
            "20260102",
            "--end-date",
            "20260131",
        ],
    )

    assert result.exit_code == 0
    assert "Synced stock.daily_basic.000001.SZ: 1 rows" in result.output
    assert DuckDBMarketData(store).daily_basic(code="000001.SZ").to_dict("records") == [
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260102",
            "total_mv": 15000.0,
            "circ_mv": 10000.0,
            "total_share": 20000.0,
        }
    ]


def test_cli_sync_daily_basic_date_writes_all_assets_for_trade_date(tmp_path, monkeypatch) -> None:
    store = MarketDataStore(tmp_path)
    monkeypatch.setattr(cli_module, "_provider_and_store", lambda: (FakeDailyBasicProvider(), store))

    result = CliRunner().invoke(
        cli,
        [
            "data",
            "sync-daily-basic-date",
            "20260102",
        ],
    )

    assert result.exit_code == 0
    assert "Synced stock.daily_basic.20260102: 2 rows" in result.output
    assert store.has_daily_basic("000001.SZ")
    assert store.has_daily_basic("600000.SH")


def _bars(code: str) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"ts_code": code, "trade_date": "20260102", "close": 10.5},
            {"ts_code": code, "trade_date": "20260105", "close": 10.2},
        ]
    )
