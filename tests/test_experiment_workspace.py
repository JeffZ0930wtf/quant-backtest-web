from pathlib import Path

from fastapi.testclient import TestClient

from app.backtest.runs import BacktestRunStore
from app.core.config import PathSettings, Settings
from app.main import create_app


def test_compact_history_and_annotations_leave_run_unchanged(tmp_path: Path) -> None:
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    store = BacktestRunStore(settings.paths.result_dir)
    client = TestClient(create_app(settings))
    record = store.create("test", {"start_date": "20260102", "assets": ["stock:000001.SZ"]})
    assert store.workspace_list()[0]["status"] == "running"
    store.save_success(record, {"metrics": {"sharpe": 0.52, "cagr": 0.08}})
    path = store.backtests_dir / f"{record.backtest_id}.json"
    original = path.read_bytes()
    url = f"/backtests/{record.backtest_id}/annotation"
    payload = {"favorite": True, "note": "调整止损"}
    assert client.put(url, json=payload).json() == payload
    row = client.get("/backtests?workspace=true").json()[0]
    assert row["favorite"] and row["note"] == payload["note"]
    assert row["cagr"] == 0.08 and row["sharpe"] == 0.52
    assert row["scope"]["start_date"] == "20260102" and "assets" not in row["scope"]
    assert row["status"] == "success"
    legacy = client.get("/backtests").json()[0]
    assert legacy["scope"] == record.scope and "note" not in legacy
    assert client.put(url, json={**payload, "note": "x" * 501}).status_code == 422
    assert client.put("/backtests/none/annotation", json=payload).status_code == 404
    assert client.put("/backtests/.invalid/annotation", json=payload).status_code == 422
    assert client.put(url, json={"favorite": False, "note": ""}).status_code == 200
    assert not store.workspace_list()[0]["favorite"]
    assert original == path.read_bytes()


def test_compact_compare_uses_saved_settings_and_preserves_scope_differences(tmp_path: Path) -> None:
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    store = BacktestRunStore(settings.paths.result_dir)
    ids = []
    for index in (0, 1):
        record = store.create("sample", {"assets": [str(i + index) for i in range(10)]}, request_snapshot={
            "request": {"initial_cash": 1000 + index, "strategy": {"params": {"seed": 1}}},
            "strategy": {"params": {"seed": 42 + index}},
            "policy": {"value": {"cost": {"fixed_fee": index}, "books": [{"book_id": "main", "weight": 1}]}},
        })
        ids.append(store.save_success(record, {
            "equity_curve": [{"trade_date": "20221201", "value": 1000}],
            "metrics": {"initial_value": 1000, "sharpe": 1.4}, "positions": [{"stock": "x"}],
            "payload": {"orders": ["order"], "open_positions": ["open"]},
        }).backtest_id)
    client = TestClient(create_app(settings))
    runs = client.post("/backtests/compare", json={"backtest_ids": ids, "compact": True}).json()["runs"]
    assert [run["backtest_id"] for run in runs] == ids
    a, b = [run["configuration"] for run in runs]
    assert a["general"]["universe"]["count"] == 10
    assert a["general"]["start_date"] == a["general"]["end_date"] == "20221201"
    assert store.workspace_list()[0]["scope"]["end_date"] == "20221201"
    assert a["general"]["universe"] != b["general"]["universe"]
    assert b["general"]["initial_cash"] == 1001
    assert a["strategy"]["params"]["seed"] == 42
    assert b["engine"]["cost"]["fixed_fee"] == 1
    assert b["strategy"]["books"][0]["book_id"] == "main" and "books" not in b["engine"]
    assert runs[0]["extensions"] == {"raw_metrics": {"sharpe": 1.4}}
    assert runs[0]["equity_curve"] and "scope" not in runs[0]
    detail = client.get(f"/backtests/{ids[0]}?workspace=true").json()
    assert detail["result"]["payload"] == {"open_positions": ["open"]}
    assert detail["request_snapshot"] == store.get(ids[0]).request_snapshot
    assert client.get(f"/backtests/{ids[0]}").json()["result"]["payload"]["orders"] == ["order"]
