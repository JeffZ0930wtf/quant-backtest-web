from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path

import pytest

from app.backtest.strategy import DecisionStrategy
from app.strategy_runtime import catalog, loader, snapshots


ACTIVE = {"0AMV_multidx", "b1-gate-v5"}


def test_catalog_exposes_only_the_two_editable_root_sources() -> None:
    entries = catalog.list_strategies()

    assert {item["key"] for item in entries} == ACTIVE
    assert all(item["editable"] is True for item in entries)
    assert len({item["source_path"] for item in entries}) == 2
    assert all(Path(item["source_path"]).parent.name == "strategies" for item in entries)
    by_key = {item["key"]: item for item in entries}
    assert by_key["b1-gate-v5"]["requirements"] == {"universe": "all_a", "assets": []}
    assert by_key["b1-gate-v5"]["books"] == [{"book_id": "main", "weight": 1.0}]
    assert by_key["0AMV_multidx"]["requirements"]["assets"] == [
        "index:932000.CSI", "index:000905.SH", "index:000300.SH",
    ]
    assert {book["book_id"] for book in by_key["0AMV_multidx"]["books"]} == {
        "idx2000", "idx500", "idx300",
    }


@pytest.mark.parametrize(
    ("name", "canonical"),
    [
        ("b1-gate-v5", "b1-gate-v5"),
        ("b1_gate_v5", "b1-gate-v5"),
    ],
)
def test_selected_legacy_names_resolve_to_the_canonical_source(name: str, canonical: str) -> None:
    assert loader.canonical_key(name) == canonical
    strategy = loader.load_strategy(name)

    assert isinstance(strategy, DecisionStrategy)
    assert strategy.key == canonical
    assert not hasattr(strategy, "run")
    assert not hasattr(strategy, "run_backtest")


@pytest.mark.parametrize("name", ["amv-v5-portfolio", "amv_v5_portfolio_a27767"])
def test_removed_amv_keys_are_retired_instead_of_aliased(name: str) -> None:
    with pytest.raises(loader.StrategyRetiredError):
        loader.canonical_key(name)


def test_old_amv_key_can_be_reused_only_after_a_new_source_is_created(tmp_path: Path) -> None:
    key = "amv_v5_portfolio_a27767"
    source = f'''from app.backtest.strategy import DecisionStrategy

class ExplicitReplacement(DecisionStrategy):
    key = "{key}"
    label = "User replacement"
    default_params = {{}}
    def on_bar(self, ctx):
        pass
'''

    with pytest.raises(loader.StrategyRetiredError):
        loader.canonical_key(key, directory=tmp_path)
    loader.save_source(key, source, directory=tmp_path)

    assert loader.load_strategy(key, directory=tmp_path).key == key


def test_decision_sdk_declares_books_without_engine_policy_selector() -> None:
    strategy = DecisionStrategy()

    assert [(book.book_id, book.weight) for book in strategy.books()] == [("main", 1.0)]
    assert strategy.select_candidates(None) is None
    assert not hasattr(strategy, "execution_policy")
    assert not hasattr(strategy, "execution_param_keys")


def test_loader_rejects_legacy_execution_policy_method_without_calling_it() -> None:
    source = '''from app.backtest.strategy import DecisionStrategy

class LegacyPolicy(DecisionStrategy):
    key = "legacy-policy"
    label = "Legacy policy"
    default_params = {}
    def execution_policy(self):
        raise AssertionError("loader must not call this method")
    def on_bar(self, ctx):
        pass
'''

    with pytest.raises(loader.StrategySourceError, match=r"execution_policy\(\) is retired"):
        loader.validate_source(source)


def test_archived_strategy_is_not_substituted_or_loaded() -> None:
    with pytest.raises(loader.StrategyRetiredError):
        loader.load_strategy("buy-and-hold")


def test_archived_key_becomes_a_valid_active_source_when_a_source_file_exists(tmp_path: Path) -> None:
    key = "buy-and-hold"
    source = '''from app.backtest.strategy import DecisionStrategy\n\nclass NewBuyAndHold(DecisionStrategy):\n    key = "buy-and-hold"\n    label = "New editable source"\n    default_params = {}\n    def on_bar(self, ctx):\n        pass\n'''

    info = loader.save_source(key, source, directory=tmp_path)
    loaded = loader.load_strategy(key, directory=tmp_path)

    assert info["editable"] is True
    assert loaded.key == key
    assert any(item["key"] == key for item in loader.list_sources(directory=tmp_path))


def test_source_crud_uses_the_actual_source_file_and_validation_is_not_a_backtest(tmp_path: Path) -> None:
    key = "b1-gate-v5"
    source = loader.read_source(key)
    validation = loader.validate_source(source, key=key)

    assert validation["valid"] is True
    assert validation["key"] == key

    info = loader.save_source(key, source, directory=tmp_path)
    saved = tmp_path / f"{key}.py"

    assert saved.read_text(encoding="utf-8") == source
    assert info["key"] == key
    assert info["editable"] is True
    loaded = loader.load_strategy(key, directory=tmp_path)
    assert isinstance(loaded, DecisionStrategy)


def test_public_run_snapshot_references_frozen_source_without_embedding_code(tmp_path: Path) -> None:
    key = "b1-gate-v5"
    source = loader.read_source(key)
    snapshot = snapshots.create_run_snapshot(
        key=key,
        source=source,
        params={"mode": "flat", "cost_bps": 0.9},
        scope={"assets": ["stock:300394.SZ"], "start_date": "20240101", "end_date": "20240131"},
        requirements={"features": ["daily_basic", "st_status"], "selection": "b1"},
        policy={"terminal": "mark", "cost_bps": 0.9},
        data_provenance={"fixture_hash": "a" * 64},
        artifact_dir=tmp_path,
    )

    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    public_json = json.dumps(snapshot, ensure_ascii=False)

    assert snapshot["strategy"]["key"] == key
    assert snapshot["strategy"]["source_hash"] == digest
    assert snapshot["strategy"]["source_ref"] == f"sha256:{digest}"
    assert source not in public_json
    assert (tmp_path / "sources" / f"{digest}.py").read_text(encoding="utf-8") == source
    assert snapshot["inputs"]["hash"]
    assert snapshot["policy"]["hash"]


def test_run_snapshot_fingerprint_covers_the_normalized_reusable_request(tmp_path: Path) -> None:
    source = "private_strategy_source = 'do not publish'\n"
    request = {
        "strategy": {
            "key": "inline-source",
            "name": "inline-source",
            "params": {"cost_bps": 0.8, "threshold": 4},
        },
        "universe": ["stock:300394.SZ"],
        "start_date": "20240101",
        "end_date": "20240131",
        "initial_cash": 250000.0,
        "adjust": "qfq",
    }
    common = {
        "key": "inline-source",
        "source": source,
        "params": request["strategy"]["params"],
        "scope": {
            "assets": [{"asset_type": "stock", "code": "300394.SZ"}],
            "start_date": "20240101",
            "end_date": "20240131",
            "adjust": "qfq",
        },
        "requirements": {"assets": (), "universe": "explicit"},
        "policy": {"cost": {"commission_bps": 0.8}},
        "data_provenance": {"price_source": "warehouse"},
        "artifact_dir": tmp_path,
    }

    first = snapshots.create_run_snapshot(**common, request=request)
    second = snapshots.create_run_snapshot(**common, request={**request, "initial_cash": 500000.0})

    assert first["request"] == request
    assert first["fingerprint"] != second["fingerprint"]



def test_loader_validates_and_round_trips_one_decision_source_without_running_it(tmp_path: Path) -> None:
    source = '''from app.backtest.strategy import DecisionStrategy\n\nclass TestB1(DecisionStrategy):\n    key = "b1-gate-v5"\n    label = "B1 test"\n    default_params = {"threshold": 0.9}\n    def on_bar(self, ctx):\n        pass\n'''
    validation = loader.validate_source(source, key="b1-gate-v5")

    assert validation["valid"] is True
    assert validation["default_params"] == {"threshold": 0.9}
    saved = loader.save_source("b1-gate-v5", source, directory=tmp_path)
    strategy = loader.load_strategy("b1-gate-v5", {"threshold": 1.1}, directory=tmp_path)

    assert saved["source_bytes"] == len(source.encode("utf-8"))
    assert isinstance(strategy, DecisionStrategy)
    assert strategy.params == {"threshold": 1.1}


def test_snapshot_hashes_input_policy_and_freezes_source_separately(tmp_path: Path) -> None:
    source = "private_strategy_source = 'do not publish'\n"
    snapshot = snapshots.create_run_snapshot(
        key="b1-gate-v5",
        source=source,
        params={"cost_bps": 0.9},
        scope={"assets": ["stock:300394.SZ"]},
        requirements={"features": ["daily_basic"]},
        policy={"fee_schedule": [["20230101", 0.9, 5.9]]},
        data_provenance={"input": "fixture"},
        artifact_dir=tmp_path,
    )

    assert snapshot["strategy"]["source_hash"] == hashlib.sha256(source.encode()).hexdigest()
    assert source not in json.dumps(snapshot)
    assert snapshot["inputs"]["hash"]
    assert snapshot["policy"]["hash"]
    assert (tmp_path / "sources" / f'{snapshot["strategy"]["source_hash"]}.py').read_text() == source



def test_execution_service_keeps_hash_only_snapshot_fields_public(tmp_path: Path) -> None:
    from app.backtest.execution import _safe_snapshot

    snapshot = snapshots.create_run_snapshot(
        key="b1-gate-v5",
        source="x = 1\n",
        params={"cost_bps": 0.9},
        scope={"assets": ["stock:300394.SZ"]},
        requirements={"features": ["daily_basic"]},
        policy={"terminal": "mark"},
        data_provenance={"inputs": [{"kind": "daily", "path": "/private/data.parquet"}]},
        artifact_dir=tmp_path,
    )

    safe = _safe_snapshot(snapshot)

    assert safe["strategy"]["source_hash"] == snapshot["strategy"]["source_hash"]
    assert safe["strategy"]["source_ref"] == snapshot["strategy"]["source_ref"]
    assert "x = 1" not in json.dumps(safe)
    assert safe["inputs"]["provenance"]["inputs"][0]["path"] == "<protected path>"



def test_strategy_source_api_reads_and_writes_the_active_root_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from app.core.config import PathSettings, Settings
    from app.main import create_app

    source_dir = tmp_path / "strategies"
    source_dir.mkdir()
    source_template = '''from app.backtest.strategy import DecisionStrategy\n\nclass ActiveSource(DecisionStrategy):\n    key = \"{key}\"\n    label = \"{label}\"\n    default_params = {{\"threshold\": 0.9}}\n    def on_bar(self, ctx):\n        pass\n'''
    for key in ACTIVE:
        source = source_template.format(key=key, label=key)
        loader.save_source(key, source, directory=source_dir)
    monkeypatch.setattr(loader, "STRATEGY_DIR", source_dir)

    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    client = TestClient(create_app(settings))

    listed = client.get("/strategies").json()
    assert {item["key"] for item in listed["strategies"]} == ACTIVE
    assert all(item["editable"] is True for item in listed["strategies"])
    assert "user" not in listed

    original = loader.read_source("b1-gate-v5")
    loaded = client.get("/strategies/b1-gate-v5")
    assert loaded.status_code == 200
    assert loaded.json() == {"key": "b1-gate-v5", "source": original}

    edited = original.replace('label = "b1-gate-v5"', 'label = "B1 edited"')
    saved = client.put("/strategies/b1-gate-v5", json={"source": edited})
    assert saved.status_code == 200
    assert saved.json()["strategy"]["label"] == "B1 edited"
    assert (source_dir / "b1-gate-v5.py").read_text(encoding="utf-8") == edited

    validation = client.post("/strategies/validate", json={"source": edited})
    assert validation.status_code == 200
    assert validation.json()["valid"] is True
    assert validation.json()["source"] == edited
    assert client.delete("/strategies/b1-gate-v5").status_code == 200


def test_migrated_and_new_sources_share_delete_rules_without_deleting_history(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi.testclient import TestClient

    from app.backtest.runs import BacktestRunStore
    from app.core.config import PathSettings, Settings
    from app.main import create_app

    source_dir = tmp_path / "strategies"
    source_dir.mkdir()
    source_template = '''from app.backtest.strategy import DecisionStrategy\n\nclass Source(DecisionStrategy):\n    key = "{key}"\n    label = "{key}"\n    default_params = {{}}\n    def on_bar(self, ctx):\n        pass\n'''
    for key in ("b1-gate-v5", "custom-source"):
        loader.save_source(key, source_template.format(key=key), directory=source_dir)
    monkeypatch.setattr(loader, "STRATEGY_DIR", source_dir)
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))
    store = BacktestRunStore(settings.paths.result_dir)
    record = store.create(
        "b1-gate-v5",
        {"assets": ["stock:300394.SZ"], "start_date": "20240101", "end_date": "20240131"},
        request_snapshot={"request": {"strategy": {"name": "b1-gate-v5"}}},
    )
    store.save_success(record, {"strategy_name": "b1-gate-v5", "metrics": {"trade_count": 0}})
    client = TestClient(create_app(settings))

    migrated_delete = client.delete("/strategies/b1-gate-v5")
    custom_delete = client.delete("/strategies/custom-source")
    historical_read = client.get(f"/backtests/{record.backtest_id}")

    assert migrated_delete.status_code == custom_delete.status_code == 200
    assert not (source_dir / "b1-gate-v5.py").exists()
    assert not (source_dir / "custom-source.py").exists()
    assert historical_read.status_code == 200
    assert historical_read.json()["request_snapshot"] == {
        "request": {"strategy": {"name": "b1-gate-v5"}}
    }



def test_old_configuration_records_remain_readable_but_cannot_be_written(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from app.core.config import PathSettings, Settings
    from app.main import create_app

    source_dir = tmp_path / "strategies"
    source_dir.mkdir()
    source_template = '''from app.backtest.strategy import DecisionStrategy\n\nclass ActiveSource(DecisionStrategy):\n    key = \"{key}\"\n    label = \"{label}\"\n    default_params = {{}}\n    def on_bar(self, ctx):\n        pass\n'''
    for key in ACTIVE:
        loader.save_source(key, source_template.format(key=key, label=key), directory=source_dir)
    monkeypatch.setattr(loader, "STRATEGY_DIR", source_dir)

    config_id = "cfg_" + "1" * 32
    revision = "a" * 64
    revisions = source_dir / ".qbw" / "versions" / config_id / "revisions"
    revisions.mkdir(parents=True)
    old_record = {
        "schema_version": 1,
        "configuration_id": config_id,
        "revision": revision,
        "strategy_id": "builtin:amv-0amv",
        "kind": "builtin",
        "engine": "legacy",
        "strategy_name": "amv-0amv",
        "label": "Historical AMV",
        "created_at": "2025-01-01T00:00:00+00:00",
        "params": {"price_source": "reference"},
        "universe": [],
    }
    record_path = revisions / f"{revision}.json"
    original_bytes = json.dumps(old_record, sort_keys=True).encode("utf-8")
    record_path.write_bytes(original_bytes)
    latest_path = source_dir / ".qbw" / "versions" / config_id / "latest.json"
    latest_path.write_text(json.dumps({"schema_version": 1, "revision": revision}), encoding="utf-8")

    client = TestClient(create_app(Settings(paths=PathSettings(
        data_dir=tmp_path / "data",
        result_dir=tmp_path / "results",
    ))))
    listed = client.get("/strategy-configurations").json()["configurations"]
    assert listed == [old_record]
    detail = client.get(f"/strategy-configurations/{config_id}?revision={revision}")
    assert detail.status_code == 200
    assert detail.json()["configuration"] == old_record
    versions = client.get(f"/strategy-configurations/{config_id}/versions").json()["versions"]
    assert versions == [old_record]
    rejected = client.post("/strategy-configurations", json={"strategy_id": "builtin:amv-0amv"})
    assert rejected.status_code == 410
    assert record_path.read_bytes() == original_bytes



def test_loader_compiles_only_a_declared_decision_strategy_source() -> None:
    source = '''from app.backtest.strategy import DecisionStrategy\nfrom app.backtest.data import DataRequirements\n\nclass InlineB1(DecisionStrategy):\n    key = \"b1-gate-v5\"\n    label = \"Inline B1\"\n    default_params = {\"threshold\": 2}\n    def requirements(self):\n        return DataRequirements()\n    def on_bar(self, ctx):\n        pass\n'''
    strategy = loader.load_source(source, {"threshold": 3})

    assert isinstance(strategy, DecisionStrategy)
    assert strategy.key == "b1-gate-v5"
    assert strategy.params == {"threshold": 3}



def test_strategy_source_api_can_create_an_editable_decision_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from app.core.config import PathSettings, Settings
    from app.main import create_app

    source_dir = tmp_path / "strategies"
    source_dir.mkdir()
    template = '''from app.backtest.strategy import DecisionStrategy\nfrom app.backtest.data import DataRequirements\n\nclass ActiveSource(DecisionStrategy):\n    key = \"{key}\"\n    label = \"{label}\"\n    default_params = {{}}\n    def on_bar(self, ctx):\n        pass\n'''
    for key in ACTIVE:
        loader.save_source(key, template.format(key=key, label=key), directory=source_dir)
    monkeypatch.setattr(loader, "STRATEGY_DIR", source_dir)
    client = TestClient(create_app(Settings(paths=PathSettings(
        data_dir=tmp_path / "data",
        result_dir=tmp_path / "results",
    ))))
    new_source = template.format(key="custom-b1-copy", label="Custom B1 copy")

    response = client.post("/strategies", json={"key": "custom-b1-copy", "source": new_source})

    assert response.status_code == 201
    assert response.json()["strategy"]["key"] == "custom-b1-copy"
    assert (source_dir / "custom-b1-copy.py").read_text(encoding="utf-8") == new_source
    listed = client.get("/strategies").json()["strategies"]
    assert {item["key"] for item in listed} == ACTIVE | {"custom-b1-copy"}
    assert client.get("/strategies/custom-b1-copy").json()["source"] == new_source



def test_retired_parameters_are_rejected_for_source_only_runs() -> None:
    source = '''from app.backtest.strategy import DecisionStrategy\n\nclass InlineB1(DecisionStrategy):\n    key = \"b1-gate-v5\"\n    label = \"Inline B1\"\n    default_params = {\"threshold\": 2}\n    def on_bar(self, ctx):\n        pass\n'''
    with pytest.raises(loader.StrategySourceError, match="Unsupported strategy parameters"):
        loader.load_source(source, {"amv_exit_timing": "same_day_close"})



@pytest.mark.parametrize("callback", ["on_bar", "on_open", "on_close"])
def test_loader_accepts_legacy_or_phase_specific_callback_sources(callback: str) -> None:
    source = f'''from app.backtest.strategy import DecisionStrategy

class PhaseStrategy(DecisionStrategy):
    key = "phase-strategy"
    label = "Phase strategy"
    default_params = {{}}
    def {callback}(self, ctx):
        pass
'''

    validation = loader.validate_source(source, key="phase-strategy")
    strategy = loader.load_source(source, key="phase-strategy")

    assert validation["valid"] is True
    assert isinstance(strategy, DecisionStrategy)
    assert callable(getattr(strategy, callback))


def test_loader_still_rejects_undeclared_legacy_amv_path_parameters() -> None:
    source = '''from app.backtest.strategy import DecisionStrategy

class StrictParams(DecisionStrategy):
    key = "strict-params"
    label = "Strict params"
    default_params = {"threshold": 3}
    def on_bar(self, ctx):
        pass
'''

    with pytest.raises(loader.StrategySourceError, match="Unsupported strategy parameters: amv_path"):
        loader.load_source(source, {"amv_path": "D:/old/amv"}, key="strict-params")


def test_validate_source_can_edit_metadata_constants_and_returns_runnable_source() -> None:
    source = '''from app.backtest.strategy import DecisionStrategy

STRATEGY_KEY = "old-key"
STRATEGY_LABEL = "Old label"

class InlineSource(DecisionStrategy):
    key = STRATEGY_KEY
    label = STRATEGY_LABEL
    default_params = {"threshold": 2}
    def on_bar(self, ctx):
        pass
'''
    label = 'New "label" with \\ and 中文'

    validation = loader.validate_source_request(source, key="new-key", label=label)
    tree = ast.parse(validation["source"])
    assignments = {
        node.targets[0].id: ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and isinstance(node.value, ast.Constant)
    }
    strategy_class = next(node for node in tree.body if isinstance(node, ast.ClassDef))

    assert validation["valid"] is True
    assert validation["key"] == "new-key"
    assert validation["label"] == label
    assert assignments["STRATEGY_KEY"] == "new-key"
    assert assignments["STRATEGY_LABEL"] == label
    class_default_params = next(
        node.value
        for node in strategy_class.body
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == "default_params"
    )
    assert ast.literal_eval(class_default_params) == {"threshold": 2}
    assert "key = STRATEGY_KEY" in validation["source"]
    assert "label = STRATEGY_LABEL" in validation["source"]
    loaded = loader.load_source(validation["source"], key="new-key")
    assert loaded.key == "new-key"
    assert loaded.params == {"threshold": 2}


def test_validate_source_keeps_shared_metadata_constant_unchanged() -> None:
    source = '''from app.backtest.strategy import DecisionStrategy

STRATEGY_KEY = "old-key"

class InlineSource(DecisionStrategy):
    key = STRATEGY_KEY
    label = "A label"
    default_params = {}
    def on_bar(self, ctx):
        pass

def helper():
    return STRATEGY_KEY
'''

    validation = loader.validate_source_request(source, key="new-key")
    tree = ast.parse(validation["source"])
    module_constant = next(
        node for node in tree.body
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == "STRATEGY_KEY"
    )
    strategy_class = next(node for node in tree.body if isinstance(node, ast.ClassDef))
    class_key = next(
        node for node in strategy_class.body
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == "key"
    )

    assert ast.literal_eval(module_constant.value) == "old-key"
    assert ast.literal_eval(class_key.value) == "new-key"
    assert validation["label"] == "A label"


def test_validate_api_rekeys_and_renames_without_saving_until_create(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi.testclient import TestClient

    from app.core.config import PathSettings, Settings
    from app.main import create_app

    source_dir = tmp_path / "strategies"
    source_dir.mkdir()
    template = '''from app.backtest.strategy import DecisionStrategy

class ActiveSource(DecisionStrategy):
    key = "{key}"
    label = "{label}"
    default_params = {{"threshold": 2}}
    def on_bar(self, ctx):
        pass
'''
    for key in ACTIVE:
        loader.save_source(key, template.format(key=key, label=key), directory=source_dir)
    monkeypatch.setattr(loader, "STRATEGY_DIR", source_dir)
    source = template.format(key="source-key", label="Original label")
    label_request = '  Quoted " name with \\ and 中文  '
    expected_label = label_request.strip()
    client = TestClient(create_app(Settings(paths=PathSettings(
        data_dir=tmp_path / "data",
        result_dir=tmp_path / "results",
    ))))

    validation = client.post("/strategies/validate", json={
        "source": source,
        "key": "copy-key",
        "label": label_request,
        "params": {"threshold": 5},
    })

    assert validation.status_code == 200
    validated = validation.json()
    assert validated["key"] == "copy-key"
    assert validated["label"] == expected_label
    assert validated["default_params"] == {"threshold": 5}
    assert "    key = 'copy-key'" in validated["source"] or '    key = "copy-key"' in validated["source"]
    assert "    label = " in validated["source"]
    assert not (source_dir / "copy-key.py").exists()

    created = client.post("/strategies", json={"key": "copy-key", "source": validated["source"]})
    assert created.status_code == 201
    assert created.json()["strategy"]["label"] == expected_label
    assert created.json()["strategy"]["default_params"] == {"threshold": 5}
    assert (source_dir / "copy-key.py").read_text(encoding="utf-8") == validated["source"]
    assert client.put("/strategies/copy-key", json={"source": source, "label": "ignored"}).status_code == 422

    empty_label = client.post("/strategies/validate", json={"source": source, "label": "  \t"})
    assert empty_label.status_code == 400
    assert "label" in empty_label.json()["detail"].lower()
    assert not (source_dir / "source-key.py").exists()


def test_validate_source_request_materializes_effective_params_as_class_defaults() -> None:
    source = '''from app.backtest.strategy import DecisionStrategy

STRATEGY_KEY = "old-key"
STRATEGY_LABEL = "Old label"
PARAM_DEFAULTS = {"threshold": 2, "mode": "flat", "optional": 8}

class InlineSource(DecisionStrategy):
    key = STRATEGY_KEY
    label = STRATEGY_LABEL
    default_params = PARAM_DEFAULTS
    def __init__(self, params=None):
        super().__init__(params)
        if not isinstance(self.params["threshold"], int):
            raise ValueError("threshold must be an integer")
    def on_bar(self, ctx):
        pass
'''
    original_source = source
    label = 'Copy "name" \\ 中文'

    validation = loader.validate_source_request(
        source,
        key="copy-key",
        label=label,
        params={"threshold": 5, "mode": None},
    )
    tree = ast.parse(validation["source"])
    module_defaults = next(
        node for node in tree.body
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == "PARAM_DEFAULTS"
    )
    strategy_class = next(node for node in tree.body if isinstance(node, ast.ClassDef))
    class_defaults = next(
        node for node in strategy_class.body
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == "default_params"
    )

    assert source == original_source
    assert ast.literal_eval(module_defaults.value) == {"threshold": 2, "mode": "flat", "optional": 8}
    assert ast.literal_eval(class_defaults.value) == {"threshold": 5, "mode": "flat", "optional": 8}
    assert validation["key"] == "copy-key"
    assert validation["label"] == label
    assert validation["default_params"] == {"threshold": 5, "mode": "flat", "optional": 8}
    assert loader.load_source(validation["source"], {}).params == validation["default_params"]


def test_validate_source_request_preserves_defaults_for_none_and_materializes_empty_params() -> None:
    source = '''from app.backtest.strategy import DecisionStrategy

class InlineSource(DecisionStrategy):
    key = "inline-source"
    label = "Inline source"
    default_params = {"threshold": 2, "mode": "flat"}
    def on_bar(self, ctx):
        pass
'''

    unchanged = loader.validate_source_request(source, params=None)
    materialized = loader.validate_source_request(source, params={})

    assert unchanged["source"] == source
    assert unchanged["default_params"] == {"threshold": 2, "mode": "flat"}
    assert materialized["default_params"] == {"threshold": 2, "mode": "flat"}
    strategy_class = next(
        node for node in ast.parse(materialized["source"]).body
        if isinstance(node, ast.ClassDef)
    )
    class_defaults = next(
        node.value
        for node in strategy_class.body
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == "default_params"
    )
    assert isinstance(class_defaults, ast.Dict)
    assert materialized["source"] != source


def test_validate_source_request_rejects_unknown_invalid_and_non_persistable_params() -> None:
    source = '''from app.backtest.strategy import DecisionStrategy

class InlineSource(DecisionStrategy):
    key = "inline-source"
    label = "Inline source"
    default_params = {"threshold": 2}
    def __init__(self, params=None):
        super().__init__(params)
        if not isinstance(self.params["threshold"], int):
            raise ValueError("threshold must be an integer")
    def on_bar(self, ctx):
        pass
'''

    with pytest.raises(loader.StrategySourceError, match="Unsupported strategy parameters"):
        loader.validate_source_request(source, params={"unknown": 1})
    with pytest.raises(loader.StrategySourceError, match="Could not initialize"):
        loader.validate_source_request(source, params={"threshold": "invalid"})
    persistable_source = '''from app.backtest.strategy import DecisionStrategy

class InlineSource(DecisionStrategy):
    key = "inline-source"
    label = "Inline source"
    default_params = {"threshold": 2}
    def on_bar(self, ctx):
        pass
'''
    with pytest.raises(loader.StrategySourceError, match="persistable"):
        loader.validate_source_request(persistable_source, params={"threshold": object()})
    with pytest.raises(loader.StrategySourceError, match="persistable"):
        loader.validate_source_request(persistable_source, params={"threshold": float("nan")})
    with pytest.raises(loader.StrategySourceError, match="string keys"):
        loader.validate_source_request(source, params={1: 2})
