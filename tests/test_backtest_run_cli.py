from __future__ import annotations

import json

import pandas as pd
from click.testing import CliRunner

from app.backtest.runs import BacktestRunStore
from app.cli import cli
from app.core.config import get_settings
from app.data.storage.parquet_store import MarketDataStore


def test_strategy_run_cli_persists_success(tmp_path, monkeypatch) -> None:
    data_dir = tmp_path / "data"
    result_dir = tmp_path / "results"
    _write_config(tmp_path, data_dir, result_dir, monkeypatch)
    _write_bars(data_dir)

    result = CliRunner().invoke(
        cli,
        [
            "strategy",
            "run",
            "buy-and-hold",
            "--asset",
            "stock:000001.SZ",
            "--start-date",
            "20260101",
            "--end-date",
            "20260131",
        ],
    )

    assert result.exit_code == 0
    payload = json.loads(result.output)
    backtest_id = payload["backtest_id"]
    assert payload["strategy_name"] == "buy-and-hold"

    record = json.loads((result_dir / "backtests" / f"{backtest_id}.json").read_text())
    assert record["status"] == "success"
    assert record["result"]["strategy_name"] == "buy-and-hold"


def test_strategy_run_cli_persists_failure(tmp_path, monkeypatch) -> None:
    data_dir = tmp_path / "data"
    result_dir = tmp_path / "results"
    _write_config(tmp_path, data_dir, result_dir, monkeypatch)

    result = CliRunner().invoke(
        cli,
        [
            "strategy",
            "run",
            "missing-strategy",
            "--asset",
            "stock:000001.SZ",
            "--start-date",
            "20260101",
            "--end-date",
            "20260131",
        ],
    )

    assert result.exit_code != 0
    assert "Unknown strategy: missing-strategy" in result.output
    records = list((result_dir / "backtests").glob("*.json"))
    assert len(records) == 1
    record = json.loads(records[0].read_text())
    assert record["status"] == "failed"
    assert record["error"]["type"] == "ValueError"
    assert record["error"]["message"] == "Unknown strategy: missing-strategy"
    assert "Unknown strategy: missing-strategy" in record["error"]["traceback"]


def test_backtest_list_cli_outputs_recent_summaries(tmp_path, monkeypatch) -> None:
    data_dir = tmp_path / "data"
    result_dir = tmp_path / "results"
    _write_config(tmp_path, data_dir, result_dir, monkeypatch)
    store = BacktestRunStore(result_dir)
    older = store.create("older-strategy", {})
    store.save_success(
        older,
        {"metrics": {"total_return": 0.01, "max_drawdown": 0.02}},
    )
    newer = store.create("newer-strategy", {})
    store.save_success(
        newer,
        {"metrics": {"total_return": 0.12, "max_drawdown": 0.03}},
    )

    result = CliRunner().invoke(cli, ["backtest", "list"])

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert [item["backtest_id"] for item in payload] == [
        newer.backtest_id,
        older.backtest_id,
    ]
    assert payload[0]["strategy_name"] == "newer-strategy"
    assert payload[0]["status"] == "success"
    assert payload[0]["total_return"] == 0.12
    assert payload[0]["max_drawdown"] == 0.03


def test_backtest_list_cli_accepts_limit_and_offset(tmp_path, monkeypatch) -> None:
    data_dir = tmp_path / "data"
    result_dir = tmp_path / "results"
    _write_config(tmp_path, data_dir, result_dir, monkeypatch)
    store = BacktestRunStore(result_dir)
    for index in range(3):
        record = store.create(f"strategy-{index}", {})
        store.save_success(record, {"metrics": {"total_return": index, "max_drawdown": 0}})

    result = CliRunner().invoke(cli, ["backtest", "list", "--limit", "1", "--offset", "1"])

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert len(payload) == 1
    assert payload[0]["strategy_name"] == "strategy-1"


def test_backtest_show_cli_outputs_full_record(tmp_path, monkeypatch) -> None:
    data_dir = tmp_path / "data"
    result_dir = tmp_path / "results"
    _write_config(tmp_path, data_dir, result_dir, monkeypatch)
    store = BacktestRunStore(result_dir)
    record = store.create("ma5-cross", {"assets": ["stock:000001.SZ"]})
    store.save_success(record, {"metrics": {"total_return": 0.12, "max_drawdown": 0.03}})

    result = CliRunner().invoke(cli, ["backtest", "show", record.backtest_id])

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload["backtest_id"] == record.backtest_id
    assert payload["strategy_name"] == "ma5-cross"
    assert payload["scope"] == {"assets": ["stock:000001.SZ"]}
    assert payload["status"] == "success"
    assert payload["result"]["metrics"]["total_return"] == 0.12


def test_backtest_show_cli_rejects_missing_id(tmp_path, monkeypatch) -> None:
    data_dir = tmp_path / "data"
    result_dir = tmp_path / "results"
    _write_config(tmp_path, data_dir, result_dir, monkeypatch)

    result = CliRunner().invoke(cli, ["backtest", "show", "missing-id"])

    assert result.exit_code != 0
    assert "Backtest run not found: missing-id" in result.output


def _write_config(tmp_path, data_dir, result_dir, monkeypatch) -> None:
    config_path = tmp_path / "settings.toml"
    config_path.write_text(
        f"""
[paths]
data_dir = "{data_dir.as_posix()}"
result_dir = "{result_dir.as_posix()}"
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("QUANT_CONFIG_PATH", config_path.as_posix())
    monkeypatch.setenv("QUANT_DATA_DIR", data_dir.as_posix())
    get_settings.cache_clear()


def _write_bars(data_dir) -> None:
    MarketDataStore(data_dir).write_daily_bars(
        pd.DataFrame(
            [
                {"ts_code": "000001.SZ", "trade_date": "20260102", "close": 10.5},
                {"ts_code": "000001.SZ", "trade_date": "20260105", "close": 10.2},
            ]
        ),
        asset_type="stock",
        code="000001.SZ",
    )
