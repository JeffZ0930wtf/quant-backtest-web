from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.backtest import adapters
from app.backtest.data import EngineData
from app.backtest.engine import BacktestEngine
from app.backtest.runs import BacktestRunStore
from app.core.config import PathSettings, Settings
from app.main import create_app


class _Result:
    trades: list[object] = []

    def __init__(self, strategy_name: str) -> None:
        self.strategy_name = strategy_name

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy_name": self.strategy_name,
            "payload": {"engine": "BacktestEngine"},
            "metrics": {"initial_value": 1_000_000.0, "final_value": 1_000_000.0},
            "trades": [],
            "equity_curve": [],
        }


def test_http_compare_uses_current_fee_policy_and_real_nested_price_source(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def prepare(requirements, _scope, _settings, *, progress=None):
        # This mirrors strategy_inputs.prepare_engine_data's real provenance shape.
        return EngineData(
            bars={},
            series={},
            features={},
            selections={},
            provenance={
                "requirements": asdict(requirements),
                "excluded_assets": [],
                "input_identities": [],
            },
        )

    monkeypatch.setattr(adapters, "needs_worker", lambda requirements: False)  # observe in-process calls
    monkeypatch.setattr(adapters, "prepare_engine_data", prepare)
    monkeypatch.setattr(
        BacktestEngine,
        "run",
        lambda _self, strategy, _data, _scope, *, initial_cash=1_000_000.0, execution_policy=None, progress=None: _Result(strategy.key),
    )
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    client = TestClient(create_app(settings))

    common_b1_request = {
        "strategy": {"name": "b1-gate-v5", "params": {}},
        "universe": ["stock:300394.SZ"],
        "start_date": "20240102",
        "end_date": "20240105",
        "initial_cash": 1_000_000.0,
        "adjust": "qfq",
    }
    real_request = {
        **common_b1_request,
        "engine_overrides": {
            "cost": {
                "commission_bps": 0.8,
                "fixed_fee": 5,
                "min_commission": 0,
                "stamp_duty_bps": 0,
            },
        },
    }
    flat_request = {
        **common_b1_request,
        "engine_overrides": {
            "cost": {
                "commission_bps": 0.8,
                "fixed_fee": 0,
                "min_commission": 0,
                "stamp_duty_bps": 0,
            },
            "fee_schedule": [{"effective_date": "20240101", "buy_bps": 0.8, "sell_bps": 0.8}],
        },
    }
    real_response = client.post("/backtest/run", json=real_request)
    flat_response = client.post("/backtest/run", json=flat_request)
    assert real_response.status_code == 200, real_response.text
    assert flat_response.status_code == 200, flat_response.text

    reference_source = '''from app.backtest.strategy import DecisionStrategy
from app.backtest.data import DataRequirements

class InlineReference(DecisionStrategy):
    key = "inline-reference"
    label = "Inline reference"
    default_params = {}
    def requirements(self):
        return DataRequirements(assets=("stock:300394.SZ",), price_source="amv_reference", warmup_bars=0)
    def on_bar(self, ctx):
        pass
'''
    reference_response = client.post("/backtest/run", json={
        "strategy": {"source": reference_source, "params": {}},
        "universe": ["stock:300394.SZ"],
        "start_date": "20240102",
        "end_date": "20240105",
        "initial_cash": 1_000_000.0,
        "adjust": "qfq",
        "engine_overrides": {"cost": {
            "commission_bps": 0.8,
            "fixed_fee": 5,
            "min_commission": 0,
            "stamp_duty_bps": 0,
        }},
    })
    assert reference_response.status_code == 200, reference_response.text

    real_id = real_response.json()["backtest_id"]
    flat_id = flat_response.json()["backtest_id"]
    reference_id = reference_response.json()["backtest_id"]
    store = BacktestRunStore(settings.paths.result_dir)
    real_snapshot = store.get(real_id).request_snapshot
    flat_snapshot = store.get(flat_id).request_snapshot
    assert real_snapshot is not None and flat_snapshot is not None
    assert real_snapshot["strategy"]["source_hash"] == flat_snapshot["strategy"]["source_hash"]
    assert real_snapshot["capital"] == flat_snapshot["capital"] == {"initial_cash": 1_000_000.0}
    real_params = real_snapshot["request"]["strategy"]["params"]
    flat_params = flat_snapshot["request"]["strategy"]["params"]
    assert real_params == flat_params
    assert not {"cost_bps", "cost_model"} & set(real_params)
    assert real_snapshot["policy"]["value"]["cost"]["fixed_fee"] == 5
    assert flat_snapshot["policy"]["value"]["cost"]["fixed_fee"] == 0
    assert real_snapshot["inputs"]["provenance"]["requirements"]["price_source"] == "warehouse"
    assert "price_source" not in real_snapshot["inputs"]["provenance"]

    compare = client.post("/backtests/compare", json={
        "backtest_ids": [real_id, flat_id, reference_id],
    })
    assert compare.status_code == 200, compare.text
    body = compare.json()
    differences = {item["field"]: item["values"] for item in body["differences"]}
    assert differences["fee_policy"][real_id] != differences["fee_policy"][flat_id]
    assert "costs" not in differences
    assert differences["price_source"] == {
        real_id: "warehouse",
        flat_id: "warehouse",
        reference_id: "amv_reference",
    }
    assert "unknown_price_source_metadata" not in body["warnings"]


@pytest.mark.parametrize(
    ("snapshot", "expected"),
    [
        ({"inputs": {"provenance": {"requirements": {"price_source": "nested-provenance"}}}}, "nested-provenance"),
        ({"inputs": {"requirements": {"price_source": "current-requirement"}}}, "current-requirement"),
        ({"request": {"strategy": {"params": {"price_source": "legacy-request"}}}}, "legacy-request"),
    ],
)
def test_compare_price_source_keeps_nested_and_legacy_request_fallbacks(
    tmp_path: Path,
    snapshot: dict[str, Any],
    expected: str,
) -> None:
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    store = BacktestRunStore(settings.paths.result_dir)
    ids = []
    for index, request_snapshot in enumerate((snapshot, {"data_provenance": {"price_source": "warehouse"}})):
        record = store.create(
            f"fixture-{index}",
            {"start_date": "20240102", "end_date": "20240105"},
            request_snapshot=request_snapshot,
        )
        ids.append(store.save_success(record, {"metrics": {}}).backtest_id)

    response = TestClient(create_app(settings)).post("/backtests/compare", json={"backtest_ids": ids})
    assert response.status_code == 200, response.text
    differences = {item["field"]: item["values"] for item in response.json()["differences"]}
    assert differences["price_source"] == {ids[0]: expected, ids[1]: "warehouse"}
