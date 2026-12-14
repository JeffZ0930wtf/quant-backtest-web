from __future__ import annotations

import json

from click.testing import CliRunner

from app.backtest.runs import BacktestRunStore
from app.cli import cli
from app.core.config import get_settings


def test_backtest_list_cli_outputs_recent_summaries(tmp_path, monkeypatch) -> None:
    result_dir = _configure(tmp_path, monkeypatch)
    store = BacktestRunStore(result_dir)
    older = store.create("older-strategy", {})
    store.save_success(older, {"metrics": {"total_return": 0.01, "max_drawdown": 0.02}})
    newer = store.create("newer-strategy", {})
    store.save_success(newer, {"metrics": {"total_return": 0.12, "max_drawdown": 0.03}})

    result = CliRunner().invoke(cli, ["backtest", "list"])

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert [item["backtest_id"] for item in payload] == [newer.backtest_id, older.backtest_id]
    assert payload[0]["strategy_name"] == "newer-strategy"
    assert payload[0]["status"] == "success"
    assert payload[0]["total_return"] == 0.12
    assert payload[0]["max_drawdown"] == 0.03


def test_backtest_list_cli_accepts_limit_and_offset(tmp_path, monkeypatch) -> None:
    result_dir = _configure(tmp_path, monkeypatch)
    store = BacktestRunStore(result_dir)
    records = []
    for index in range(3):
        record = store.create(f"strategy-{index}", {})
        store.save_success(record, {"metrics": {"total_return": index, "max_drawdown": 0}})
        records.append(record)

    result = CliRunner().invoke(cli, ["backtest", "list", "--limit", "1", "--offset", "1"])

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert len(payload) == 1
    assert payload[0]["backtest_id"] == records[1].backtest_id


def test_backtest_show_cli_outputs_full_record(tmp_path, monkeypatch) -> None:
    result_dir = _configure(tmp_path, monkeypatch)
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
    _configure(tmp_path, monkeypatch)

    result = CliRunner().invoke(cli, ["backtest", "show", "missing-id"])

    assert result.exit_code != 0
    assert "Backtest run not found: missing-id" in result.output


def _configure(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    result_dir = tmp_path / "results"
    config = tmp_path / "settings.toml"
    config.write_text(
        f'[paths]\ndata_dir = "{data_dir.as_posix()}"\nresult_dir = "{result_dir.as_posix()}"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("QUANT_CONFIG_PATH", config.as_posix())
    monkeypatch.setenv("QUANT_DATA_DIR", data_dir.as_posix())
    get_settings.cache_clear()
    return result_dir