from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.backtest.runs import BacktestRunStore
from app.core.config import PathSettings, Settings
from app.main import create_app


def _saved_run(
    store: BacktestRunStore,
    *,
    strategy_name: str,
    start_date: str,
    end_date: str,
    initial_value: float,
    final_value: float,
    price_source: str | None = None,
    extensions: dict[str, Any] | None = None,
    total_return: float | None = None,
) -> str:
    snapshot = None
    if price_source is not None:
        snapshot = {
            "schema_version": 1,
            "effective_request": {"initial_cash": initial_value},
            "data_provenance": {
                "schema_version": 1,
                "verification": "content",
                "price_source": price_source,
                "inputs": [],
                "effective_scope": {"start_date": start_date, "end_date": end_date},
            },
            "replayability": {"status": "incomplete", "reason_codes": ["fixture_missing_source"]},
        }
    record = store.create(
        strategy_name,
        {"start_date": start_date, "end_date": end_date, "assets": []},
        request_snapshot=snapshot,
    )
    payload: dict[str, Any] = {
        "strategy_name": strategy_name,
        "scope": {"start_date": start_date, "end_date": end_date, "assets": []},
        "metrics": {
            "initial_value": initial_value,
            "final_value": final_value,
            "total_return": total_return if total_return is not None else final_value / initial_value - 1,
            "max_drawdown": -0.12,
            "legacy_extra_metric": 99,
        },
        "equity_curve": [
            {"trade_date": start_date, "value": initial_value},
            {"trade_date": end_date, "value": final_value},
        ],
        "trades": [{"trade_date": end_date, "side": "buy"}],
        "payload": extensions or {},
    }
    if price_source is not None:
        payload["price_source"] = price_source
    return store.save_success(record, payload).backtest_id


def test_compare_endpoint_keeps_request_order_maps_metric_aliases_and_preserves_extensions(tmp_path: Path) -> None:
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    store = BacktestRunStore(settings.paths.result_dir)
    first = _saved_run(
        store, strategy_name="buy-and-hold", start_date="20260101", end_date="20260105",
        initial_value=1000, final_value=1100, price_source="reference",
        extensions={"trade_analysis": {"round_trips": 1}, "positions": [{"code": "000001.SZ"}]},
    )
    second = _saved_run(
        store, strategy_name="amv-0amv", start_date="20260102", end_date="20260105",
        initial_value=2000, final_value=1900, total_return=-0.42,
    )
    client = TestClient(create_app(settings))
    response = client.post("/backtests/compare", json={"backtest_ids": [second, first]})
    assert response.status_code == 200
    body = response.json()
    assert [item["backtest_id"] for item in body["runs"]] == [second, first]
    assert body["metric_keys"] == ["start_value", "end_value", "total_return", "max_drawdown"]
    assert body["runs"][0]["metrics"]["start_value"] == 2000
    assert body["runs"][0]["metrics"]["end_value"] == 1900
    assert body["runs"][0]["metrics"]["total_return"] == -0.42
    assert body["runs"][1]["metrics"]["start_value"] == 1000
    assert body["runs"][1]["metrics"]["end_value"] == 1100
    assert body["runs"][1]["extensions"]["raw_metrics"]["legacy_extra_metric"] == 99
    assert body["runs"][1]["extensions"]["trade_analysis"] == {"round_trips": 1}
    assert body["runs"][1]["extensions"]["positions"] == [{"code": "000001.SZ"}]
    assert body["runs"][1]["equity_curve"] == [
        {"trade_date": "20260101", "value": 1000},
        {"trade_date": "20260105", "value": 1100},
    ]
    diff_fields = {item["field"]: item["values"] for item in body["differences"]}
    assert diff_fields["start_date"] == {second: "20260102", first: "20260101"}
    assert diff_fields["initial_cash"] == {second: "unknown", first: 1000}
    assert diff_fields["price_source"] == {second: "unknown", first: "reference"}
    assert body["runs"][0]["replayability"]["available"] is False
    assert "missing_request_snapshot" in body["runs"][0]["replayability"]["reason_codes"]
    detail = client.get(f"/backtests/{first}")
    assert detail.status_code == 200
    assert detail.json()["result"]["metrics"]["initial_value"] == 1000


def test_compare_rejects_path_like_ids_before_store_access(tmp_path: Path, monkeypatch) -> None:
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    client = TestClient(create_app(settings))
    accessed: list[str] = []

    def forbidden_get(self, backtest_id: str):
        accessed.append(backtest_id)
        raise AssertionError("invalid identifier reached the store")

    monkeypatch.setattr(BacktestRunStore, "get", forbidden_get)
    response = client.post("/backtests/compare", json={"backtest_ids": ["valid-id", "../secrets.json"]})
    assert response.status_code in {400, 422}
    assert accessed == []


def test_compare_requires_two_to_five_distinct_ids(tmp_path: Path) -> None:
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    client = TestClient(create_app(settings))
    store = BacktestRunStore(settings.paths.result_dir)
    one = _saved_run(
        store, strategy_name="buy-and-hold", start_date="20260101", end_date="20260105",
        initial_value=1000, final_value=1100,
    )
    assert client.post("/backtests/compare", json={"backtest_ids": [one]}).status_code == 422
    assert client.post("/backtests/compare", json={"backtest_ids": [one, one]}).status_code == 422
    assert client.post("/backtests/compare", json={"backtest_ids": [one] * 6}).status_code == 422