from __future__ import annotations

import ast
import json
from types import SimpleNamespace
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def test_legacy_execution_modules_and_imports_are_removed_from_active_tree() -> None:
    root = Path(__file__).resolve().parents[1]
    retired_paths = (
        "app/strategy",
        "app/backtest/unified.py",
        "app/backtest/models.py",
        "app/backtest/portfolio.py",
        "app/backtest/walkforward.py",
        "app/factors",
        "app/screener/engine.py",
        "app/screener/models.py",
        "app/screener/rules.py",
        "app/portfolio_engine",
        "app/portfolio_rules",
        "app/signals/service.py",
        "app/signals/configuration.py",
        "scripts/operations/daily_signal.py",
        "scripts/research/run_amv.py",
        "scripts/research/walkforward.py",
        "research/amv",

    )
    present = [path for path in retired_paths if (root / path).exists()]
    assert present == [], f"legacy execution paths are still active: {present}"

    forbidden_prefixes = (
        "app.strategy",
        "app.factors",
        "app.portfolio_engine",
        "app.portfolio_rules",
        "app.backtest.unified",
        "app.screener.engine",
        "app.screener.models",
        "app.screener.rules",
    )
    active_roots = (root / "app", root / "scripts", root / "tests")
    violations: list[str] = []
    for base in active_roots:
        if not base.exists():
            continue
        for path in base.rglob("*.py"):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            except (OSError, SyntaxError):
                continue
            for node in ast.walk(tree):
                module = None
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        module = alias.name
                        if module == "app.strategy" or any(module == item or module.startswith(item + ".") for item in forbidden_prefixes):
                            violations.append(f"{path.relative_to(root).as_posix()}: import {module}")
                elif isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                    if module == "app.backtest" and any(alias.name == "unified" for alias in node.names):
                        violations.append(f"{path.relative_to(root).as_posix()}: from app.backtest import unified")
                    if module == "app.strategy" or any(module.startswith(item + ".") or module == item for item in forbidden_prefixes):
                        violations.append(f"{path.relative_to(root).as_posix()}: from {module} import ...")
    assert violations == [], "active legacy imports remain:\n" + "\n".join(violations)


def _app(tmp_path: Path):
    settings = Settings()
    settings.paths.result_dir = tmp_path / "results"
    settings.paths.data_dir = tmp_path / "data"
    settings.scheduler.enabled = False
    return create_app(settings)


def test_factor_execution_and_plan_mutation_are_retired_but_expression_remains(tmp_path, monkeypatch):
    from app.screener.workflow import ScreenWorkflow

    def fake_run(self, mode, request):
        if mode == "factor":
            payload = {
                "trade_date": request["trade_date"], "universe_count": 1,
                "candidate_count": 0, "results": [], "warnings": [],
            }
        else:
            payload = {"mode": mode, "results": []}
        return SimpleNamespace(payload=payload)

    monkeypatch.setattr(ScreenWorkflow, "run", fake_run)
    with TestClient(_app(tmp_path)) as client:
        factor_request = {
            "trade_date": "20261201",
            "universe": {"type": "manual", "codes": ["000001.SZ"]},
            "factors": [], "indicators": [], "filters": [], "sort": [], "limit": 5,
        }
        assert client.post("/screener/run", json=factor_request).status_code == 410
        assert client.post("/factors/preview", json=factor_request).status_code == 410
        assert client.get("/factors").status_code == 410
        factor_plan = {"name": "old factor plan", "mode": "factor", "request": factor_request}
        assert client.post("/screen/plans", json=factor_plan).status_code == 410
        assert client.post(
            "/screen/run", json={"as_of": "20261201", "universe": "all_a", "expression": "close > 0"}
        ).json()["mode"] == "expression"


def test_legacy_factor_plan_and_result_remain_readable_without_mutation(tmp_path):
    from hashlib import sha256

    settings_app = _app(tmp_path)
    result_dir = settings_app.state.settings.paths.result_dir
    plan_id = "sp_" + "a" * 32
    request = {
        "trade_date": "20261201",
        "universe": {"type": "manual", "codes": ["000001.SZ"]},
        "factors": [{"id": "close", "kind": "market", "params": {}, "alias": None}],
        "indicators": [], "filters": [], "sort": [], "limit": 5,
    }
    revision = sha256(json.dumps({"mode": "factor", "request": request}, sort_keys=True,
                                 separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    plan_dir = result_dir / "screen_plans" / plan_id
    (plan_dir / "revisions").mkdir(parents=True)
    revision_doc = {
        "schema_version": 1, "plan_id": plan_id, "revision": revision,
        "name": "Old factor plan", "mode": "factor", "request": request,
        "created_at": "2026-12-08T10:00:00+00:00",
    }
    revision_path = plan_dir / "revisions" / f"{revision}.json"
    revision_path.write_text(json.dumps(revision_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    revision_bytes = revision_path.read_bytes()
    latest_path = plan_dir / "latest.json"
    latest_doc = {"schema_version": 1, "plan_id": plan_id, "revision": revision,
                  "name": "Old factor plan", "mode": "factor", "updated_at": "2026-12-08T10:00:00+00:00"}
    latest_path.write_text(json.dumps(latest_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    latest_bytes = latest_path.read_bytes()

    screen_id = "scr_" + "b" * 32
    result_path = result_dir / "screens" / f"{screen_id}.json"
    result_path.parent.mkdir(parents=True)
    result_doc = {
        "schema_version": 1, "screen_id": screen_id, "task_id": "task-old",
        "mode": "factor", "as_of": "20261201", "plan_id": plan_id,
        "plan_revision": revision, "payload": {"candidate_count": 1, "results": [{"code": "000001.SZ"}]},
        "selection_snapshot": {"mode": "factor", "assets": [{"asset_type": "stock", "code": "000001.SZ"}]},
    }
    result_path.write_text(json.dumps(result_doc, ensure_ascii=False) + "\n", encoding="utf-8")
    result_bytes = result_path.read_bytes()

    with TestClient(settings_app) as client:
        assert client.get("/screen/plans").json()["plans"][0]["mode"] == "factor"
        assert client.get(f"/screen/plans/{plan_id}").json()["plan"]["request"] == request
        assert client.post(f"/screen/plans/{plan_id}/run", json={"revision": revision}).status_code == 410
        assert client.get(f"/screen/results/{screen_id}").json() == result_doc

    assert revision_path.read_bytes() == revision_bytes
    assert latest_path.read_bytes() == latest_bytes
    assert result_path.read_bytes() == result_bytes


def test_signal_writes_are_retired_and_history_ledger_reads_preserve_bytes(tmp_path):
    app = _app(tmp_path)
    result_dir = app.state.settings.paths.result_dir
    signal_dir = result_dir / "signals"
    signal_dir.mkdir(parents=True)
    ledger_path = result_dir / "state" / "ledger.json"
    ledger_path.parent.mkdir(parents=True)
    record = {
        "as_of": "2026-12-05", "action": "hold",
        "position": {"in_position": True, "entry_date": "2026-12-01", "entry_price": 12.5},
    }
    index_bytes = (json.dumps([{"as_of": "2026-12-05", "action": "hold"}]) + "\n").encode()
    signal_bytes = (json.dumps(record) + "\n").encode()
    ledger_bytes = b'{"in_position":true,"entry_date":"2026-12-01","entry_price":12.5,"note":"kept"}\n'
    (signal_dir / "index.json").write_bytes(index_bytes)
    (signal_dir / "2026-12-05.json").write_bytes(signal_bytes)
    ledger_path.write_bytes(ledger_bytes)

    with TestClient(app) as client:
        assert client.get("/signals/latest").json() == record
        assert client.get("/signals/history").json()["count"] == 1
        assert client.get("/signals/2026-12-05").json() == record
        assert client.get("/signals/ledger").json()["ledger"]["note"] == "kept"
        assert client.post("/signals/run", json={"as_of": "2026-12-05"}).status_code == 410
        assert client.put("/signals/ledger", json={"in_position": False}).status_code == 410
        assert client.put("/signals/configuration", json={"configuration_id": None}).status_code == 410

    assert (signal_dir / "index.json").read_bytes() == index_bytes
    assert (signal_dir / "2026-12-05.json").read_bytes() == signal_bytes
    assert ledger_path.read_bytes() == ledger_bytes


def test_scheduler_registers_only_weekday_data_update():
    from app.signals import scheduler as scheduler_module

    scheduler = scheduler_module.build_scheduler(Settings())
    jobs = scheduler.get_jobs()
    assert [job.id for job in jobs] == ["daily-data-update"]
    assert jobs[0].func is scheduler_module.run_data_update_job



def test_retired_strategy_and_portfolio_entrypoints_report_their_new_contract(tmp_path):
    request_scope = {
        "assets": [{"asset_type": "stock", "code": "300394.SZ"}],
        "start_date": "20240101",
        "end_date": "20240105",
        "frequency": "daily",
        "adjust": "none",
    }
    with TestClient(_app(tmp_path)) as client:
        unknown = client.post("/strategy/run", json={
            "strategy_name": "custom-key-without-source", "scope": request_scope,
        })
        retired = client.post("/strategy/run", json={
            "strategy_name": "buy-and-hold", "scope": request_scope,
        })
        portfolio_backtest = client.post("/portfolio-backtest/run", json={})
        portfolio_list = client.get("/portfolio-strategies")
        portfolio_run = client.post("/portfolio-strategies/run", json={})

    assert unknown.status_code == 404
    assert "source not found" in unknown.json()["detail"].lower()
    assert retired.status_code == 410
    assert portfolio_backtest.status_code == 410
    assert portfolio_list.status_code == 410
    assert portfolio_run.status_code == 410