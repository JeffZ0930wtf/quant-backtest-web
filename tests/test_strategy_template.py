from __future__ import annotations

from fastapi.testclient import TestClient

from app.strategy_runtime import loader
from app.strategy_runtime.authoring import DraftRequest, ReviewFinding, SourceDraft
from app.strategy_runtime.template import generate_strategy_template, new_strategy_draft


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


def test_manual_and_assisted_editing_use_the_same_unsaved_draft():
    draft = new_strategy_draft("research")
    request = DraftRequest(goal="add a holding rule", current=draft)
    assert request.current == SourceDraft("strategy", "research", generate_strategy_template("research"))
    assert request.components == ()


def test_review_only_reads_referenced_source_without_execution_or_saving(tmp_path, monkeypatch):
    monkeypatch.setattr(loader, "PROJECT_ROOT", tmp_path)
    root = tmp_path / "strategies"
    folder = root / "blocks" / "selection"
    folder.mkdir(parents=True)
    (folder / "shared.py").write_text("raise RuntimeError('not executable')\nTHRESHOLD = 5\n")
    (folder / "filter.py").write_text("from strategies.blocks.selection.shared import THRESHOLD\n")
    (folder / "unused.py").write_text("invalid python!")
    source = "from strategies.blocks.selection.filter import THRESHOLD\nraise RuntimeError('draft')\n"
    draft = SourceDraft("strategy", "example", source)
    review = loader.prepare_review(draft, parameters={"size": 3}, execution_assumptions={"settlement": "T+1"})
    assert review.strategy == draft
    assert [block.name for block in review.components] == ["selection.shared", "selection.filter"]
    assert review.components[1].source == (folder / "filter.py").read_text()
    assert review.parameters == {"size": 3} and review.execution_assumptions == {"settlement": "T+1"}
    assert not (root / "example.py").exists()
    finding = ReviewFinding(
        kind="conflict", locations=("entry", "exit"), trigger="buy and sell on one bar",
        impact="unplanned re-entry", current_rule=None, suggested_rule="prioritize the exit",
        confirmation_question="Allow same-day re-entry?",
    )
    assert finding.current_rule is None and finding.confirmation_question
    assert review.strategy.source == source
