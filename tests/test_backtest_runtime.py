"""Runtime boundaries shared by HTTP, CLI and replay."""
import json
import sys

import pytest

from app.backtest import adapters
from app.backtest.commands import RunCommand
from app.backtest.data import DataRequirements
from app.backtest.execution import BacktestExecutionService, _safe_snapshot, _task_metadata
from app.backtest.memory import MIB, available_bytes, worker_budget
from app.backtest.worker import needs_worker
from app.core.config import get_settings
from app.tasks.service import TaskService


def test_uses_tighter_parent_headroom_and_recalculates_at_launch(tmp_path):
    proc = tmp_path / "proc"
    group = tmp_path / "groups"
    (proc / "self").mkdir(parents=True)
    (proc / "self/cgroup").write_text("0::/users/job\n")
    (proc / "meminfo").write_text(f"MemAvailable: {60 * 1024**2} kB\n")
    (group / "users/job").mkdir(parents=True)
    (group / "users/job/memory.max").write_text("max")
    (group / "users/memory.max").write_text(str(50000 * MIB))
    current = group / "users/memory.current"
    current.write_text(str(10000 * MIB))
    assert worker_budget(available_bytes(proc, group)) == 2000 * MIB
    current.write_text(str(30000 * MIB))
    assert worker_budget(available_bytes(proc, group)) == 1000 * MIB
    current.write_text(str(49000 * MIB))
    with pytest.raises(MemoryError, match="预算"):
        worker_budget(available_bytes(proc, group))


def test_task_compacts_only_large_lists_and_retains_fingerprint():
    assets = [f"stock:{i:06}.SZ" for i in range(6000)]
    raw = {"request_snapshot": {"request": {"universe": assets}, "scope": {"assets": assets}},
           "submission_fingerprint": "a" * 64, "params": {"assets": assets[:150]}}
    compact = _task_metadata(raw)
    assert compact["submission_fingerprint"] == raw["submission_fingerprint"]
    assert compact["params"] == raw["params"]
    refs = compact["request_snapshot"]
    assert refs["request"]["universe_ref"] == refs["scope"]["assets_ref"]
    assert refs["scope"]["assets_ref"]["count"] == 6000
    assert len(json.dumps(compact)) < 5000
    assert raw["request_snapshot"]["request"]["universe"] is assets
    raw["request_snapshot"]["request"]["universe"] = assets[::-1]
    assert _task_metadata(raw)["request_snapshot"]["request"] != refs["request"]
    assert _task_metadata({"universe": assets[:1]}) == {"universe": assets[:1]}


def test_public_snapshot_rejects_secrets_and_nonfinite_values_in_one_pass():
    safe = _safe_snapshot({"source": "raw", "api_token": "bad", "price_path": "hidden",
                           "lineage": {"accepted_changes": {"source": True}},
                           "items": [float("inf"), "password=bad", 123, {"password": "bad"}],
                           "replayability": {}})
    assert safe["items"] == [123, {}]
    assert "bad" not in json.dumps(safe) and safe["price_path"] == "<protected path>"
    assert safe["lineage"]["accepted_changes"]["source"] is True
    assert safe["replayability"]["status"] == "incomplete"


@pytest.mark.skipif(sys.platform != "linux", reason="Linux worker runtime")
def test_all_a_worker_and_embedded_engine_return_same_trades(tmp_path, monkeypatch):
    if available_bytes() // 20 < 1500 * MIB:
        pytest.skip("insufficient host capacity to run integration fixture at 1/20")
    assert needs_worker(DataRequirements(universe="all_a"))
    settings = get_settings().model_copy(deep=True)
    settings.paths.result_dir = tmp_path / "results"
    service = BacktestExecutionService(settings, TaskService(settings.paths.result_dir))
    codes = ["300394.SZ", "301280.SZ", "300354.SZ", "603967.SH", "002786.SZ", "300781.SZ"]
    payload = {"strategy": {"name": "b1-gate-v5", "params": {}}, "adjust": "qfq",
               "universe": ["stock:" + code for code in codes], "initial_cash": 1000000,
               "start_date": "20240101", "end_date": "20261130"}
    try:
        isolated = service.run(RunCommand(entry="unified", payload=payload, persist=False)).payload
        monkeypatch.setattr(adapters, "needs_worker", lambda requirements: False)
        embedded = service.run(RunCommand(entry="unified", payload=payload, persist=False)).payload
    finally:
        service.shutdown(wait=True)
    assert isolated["trades"]
    for name in ("trades", "equity_curve", "metrics"):
        assert isolated[name] == embedded[name]
    stats = isolated["payload"]["runtime"]
    assert stats["peak_rss_bytes"] <= stats["peak_virtual_bytes"] <= stats["limit_bytes"]
    assert stats["limit_bytes"] == stats["available_bytes"] // 20
    assert stats["price_cache_bytes"] <= stats["limit_bytes"] // 5
