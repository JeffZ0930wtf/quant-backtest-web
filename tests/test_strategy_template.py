from __future__ import annotations

from fastapi.testclient import TestClient

from app.strategy_runtime import loader
from app.strategy_runtime.template import generate_strategy_template


def test_single_template_is_valid_decision_source_without_engine_policy() -> None:
    source = generate_strategy_template("new-template-strategy")

    validation = loader.validate_source(source, key="new-template-strategy")
    strategy = loader.load_source(source, key="new-template-strategy")

    assert validation["valid"] is True
    assert validation["default_params"] == {}
    assert strategy.books()[0].book_id == "main"
    assert "execution_policy" not in source
    assert "ctx.buy(" in source and "ctx.sell(" in source
    assert "待填写" in source


def test_template_endpoint_precedes_strategy_key_route_and_does_not_save(tmp_path, monkeypatch) -> None:
    from app.core.config import PathSettings, Settings
    from app.main import create_app

    source_dir = tmp_path / "strategies"
    source_dir.mkdir()
    monkeypatch.setattr(loader, "STRATEGY_DIR", source_dir)
    client = TestClient(create_app(Settings(paths=PathSettings(
        data_dir=tmp_path / "data",
        result_dir=tmp_path / "results",
    ))))

    response = client.get("/strategies/template/source", params={"key": "draft-1"})

    assert response.status_code == 200
    assert response.json() == {"key": "draft-1", "source": generate_strategy_template("draft-1")}
    assert not (source_dir / "draft-1.py").exists()
    assert client.get("/strategies/template/source", params={"key": "../outside"}).status_code == 400


def test_template_key_remains_a_valid_strategy_key(tmp_path, monkeypatch) -> None:
    from app.core.config import PathSettings, Settings
    from app.main import create_app

    source_dir = tmp_path / "strategies"
    source_dir.mkdir()
    monkeypatch.setattr(loader, "STRATEGY_DIR", source_dir)
    client = TestClient(create_app(Settings(paths=PathSettings(
        data_dir=tmp_path / "data",
        result_dir=tmp_path / "results",
    ))))

    generated = client.get("/strategies/template/source", params={"key": "template"})
    assert generated.status_code == 200
    source = generated.json()["source"]
    created = client.post("/strategies", json={"key": "template", "source": source})

    assert created.status_code == 201
    assert client.get("/strategies/template").json() == {"key": "template", "source": source}
