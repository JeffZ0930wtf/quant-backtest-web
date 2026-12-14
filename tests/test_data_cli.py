from __future__ import annotations

import json

import pandas as pd
from click.testing import CliRunner

import app.cli as cli_module
from app.cli import cli
from app.core.config import PathSettings, Settings, get_settings
from app.data.sync.runs import SyncRunStore
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore


class FakeDailyBasicProvider:
    def __init__(self) -> None:
        self.daily_basic_date_calls: list[str] = []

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
        self.daily_basic_date_calls.append(trade_date)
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


class FakeFullMarketCliProvider:
    def __init__(self) -> None:
        self.daily_calls: list[str] = []
        self.daily_basic_calls: list[str] = []

    def fetch_daily_by_trade_date(self, *, trade_date: str) -> pd.DataFrame:
        self.daily_calls.append(trade_date)
        return pd.DataFrame(
            [
                _raw_daily("000001.SZ", trade_date, 10.5),
                _raw_daily("600000.SH", trade_date, 8.5),
            ]
        )

    def fetch_daily_basic_by_trade_date(self, *, trade_date: str) -> pd.DataFrame:
        self.daily_basic_calls.append(trade_date)
        return pd.DataFrame(
            [
                _raw_daily_basic("000001.SZ", trade_date, 1.5),
                _raw_daily_basic("600000.SH", trade_date, 2.5),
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


def test_cli_data_status_outputs_health_fields(tmp_path, monkeypatch) -> None:
    store = MarketDataStore(tmp_path)
    store.write_stock_basic(pd.DataFrame([{"ts_code": "000001.SZ"}]))
    monkeypatch.setenv("QUANT_DATA_DIR", tmp_path.as_posix())
    get_settings.cache_clear()

    result = CliRunner().invoke(cli, ["data", "status"])

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert "daily_ready_ratio" in payload
    assert "daily_basic_ready_ratio" in payload
    assert "daily_health" in payload
    assert "daily_basic_health" in payload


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
    provider = FakeDailyBasicProvider()
    monkeypatch.setattr(cli_module, "_provider_and_store", lambda: (provider, store))
    monkeypatch.setattr(
        cli_module,
        "get_settings",
        lambda: Settings(paths=PathSettings(data_dir=tmp_path, result_dir=tmp_path / "results")),
    )

    result = CliRunner().invoke(
        cli,
        [
            "data",
            "sync-daily-basic-date",
            "20260102",
        ],
    )

    assert result.exit_code == 0
    assert provider.daily_basic_date_calls == ["20260102"]
    assert "Synced stock.daily_basic.20260102: 2 rows" in result.output
    assert store.has_daily_basic("000001.SZ")
    assert store.has_daily_basic("600000.SH")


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


def _bars(code: str) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"ts_code": code, "trade_date": "20260102", "close": 10.5},
            {"ts_code": code, "trade_date": "20260105", "close": 10.2},
        ]
    )


def _write_calendar(store: MarketDataStore, dates: list[str]) -> None:
    store.write_trade_calendar(
        pd.DataFrame(
            [
                {
                    "exchange": "SSE",
                    "cal_date": trade_date,
                    "is_open": 1,
                    "pretrade_date": None,
                }
                for trade_date in dates
            ]
        )
    )


def _raw_daily(code: str, trade_date: str, close: float) -> dict[str, object]:
    return {
        "ts_code": code,
        "trade_date": trade_date,
        "open": close,
        "high": close,
        "low": close,
        "close": close,
        "vol": 1.0,
        "amount": 10.0,
    }


def _raw_daily_basic(code: str, trade_date: str, total_mv: float) -> dict[str, object]:
    return {
        "ts_code": code,
        "trade_date": trade_date,
        "total_mv": total_mv,
        "circ_mv": total_mv,
        "total_share": 2.0,
    }

def test_cli_sync_daily_basic_date_hides_provider_failure(tmp_path, monkeypatch) -> None:
    class FailingProvider:
        def fetch_daily_basic_by_trade_date(self, *, trade_date: str) -> pd.DataFrame:
            raise ValueError("token=sentinel-old-cli-secret")

    store = MarketDataStore(tmp_path / "data")
    settings = Settings(paths=PathSettings(data_dir=store.base_dir, result_dir=tmp_path / "results"))
    monkeypatch.setattr(cli_module, "_provider_and_store", lambda: (FailingProvider(), store))
    monkeypatch.setattr(cli_module, "get_settings", lambda: settings)

    result = CliRunner().invoke(cli, ["data", "sync-daily-basic-date", "20260102"])

    assert result.exit_code != 0
    assert "sentinel-old-cli-secret" not in result.output
    result_files = list((settings.paths.result_dir / "data_updates").glob("*.json"))
    assert len(result_files) == 1
    assert "sentinel-old-cli-secret" not in result_files[0].read_text(encoding="utf-8")
    assert not (store.base_dir / "stock" / "daily_basic").exists()
