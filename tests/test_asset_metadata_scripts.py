from __future__ import annotations

import importlib.util
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _load_script(name: str, relative_path: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_build_asset_names_uses_shared_catalog_upsert_and_preserves_curated_extras(tmp_path, monkeypatch) -> None:
    module = _load_script("build_asset_names_under_test", "scripts/ingestion/build_asset_names.py")
    data_dir = tmp_path / "data"
    catalog_path = data_dir / "asset_names.json"
    catalog_path.parent.mkdir(parents=True)
    catalog_path.write_text(
        json.dumps(
            {
                "generated_at": "old",
                "sources": {"legacy": 7},
                "root_custom": {"owner": "keep"},
                "assets": {
                    "600000.SH": {"name": "旧名", "type": "stock", "pinyin": "old", "initials": "o"},
                    "510300.SH": {"name": "人工别名", "type": "etf", "custom": "keep"},
                    "999999.SH": {"name": "自定义", "type": "index", "custom": "keep"},
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(module, "DATA_DIR", data_dir)
    monkeypatch.setattr(module, "ensure_pinyin_file", lambda refresh=False: tmp_path / "pinyin.txt")
    monkeypatch.setattr(module, "load_pinyin_table", lambda path: {})
    monkeypatch.setattr(module, "read_token", lambda: "")
    monkeypatch.setattr(module, "collect_local_codes", lambda: {"600000.SH": "stock"})
    monkeypatch.setattr(module, "to_pinyin", lambda name, table: (f"py-{name}", f"i-{name}"))

    result = module.build()

    saved = json.loads(catalog_path.read_text(encoding="utf-8"))
    assert result["assets"]["600000.SH"]["name"] == "600000.SH"
    assert saved["assets"]["600000.SH"]["name"] == "600000.SH"
    assert saved["assets"]["510300.SH"]["name"] == "沪深300ETF"
    assert saved["assets"]["510300.SH"]["custom"] == "keep"
    assert saved["assets"]["999999.SH"]["custom"] == "keep"
    assert "600000.SH" in saved["assets"]
    assert saved["sources"] == {"stock_basic": 0, "curated": len(module.CURATED), "pinyin": "pinyin.txt"}
    assert saved["root_custom"] == {"owner": "keep"}


def test_sync_benchmarks_name_update_uses_shared_upsert_and_keeps_extras(tmp_path) -> None:
    module = _load_script("sync_benchmarks_under_test", "scripts/ingestion/sync_benchmarks.py")
    catalog_path = tmp_path / "asset_names.json"
    catalog_path.write_text(
        json.dumps(
            {
                "assets": {
                    "000300.SH": {
                        "name": "old name",
                        "type": "index",
                        "pinyin": "old-pinyin",
                        "initials": "old",
                        "custom": {"source": "manual"},
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    changed = module.update_names(catalog_path, {"000300.SH": ("沪深300", "index")})

    saved = json.loads(catalog_path.read_text(encoding="utf-8"))
    assert changed == 1
    assert saved["assets"]["000300.SH"] == {
        "name": "沪深300",
        "type": "index",
        "pinyin": "old-pinyin",
        "initials": "old",
        "custom": {"source": "manual"},
    }
    assert module.update_names(catalog_path, {"000300.SH": ("沪深300", "index")}) == 0


def test_build_asset_names_writes_sources_for_a_fresh_catalog(tmp_path, monkeypatch) -> None:
    module = _load_script("build_asset_names_fresh_under_test", "scripts/ingestion/build_asset_names.py")
    data_dir = tmp_path / "fresh-data"
    monkeypatch.setattr(module, "DATA_DIR", data_dir)
    monkeypatch.setattr(module, "ensure_pinyin_file", lambda refresh=False: tmp_path / "pinyin.txt")
    monkeypatch.setattr(module, "load_pinyin_table", lambda path: {})
    monkeypatch.setattr(module, "read_token", lambda: "")
    monkeypatch.setattr(module, "collect_local_codes", lambda: {})
    monkeypatch.setattr(module, "to_pinyin", lambda name, table: (f"py-{name}", f"i-{name}"))

    result = module.build()

    saved = json.loads((data_dir / "asset_names.json").read_text(encoding="utf-8"))
    assert saved["sources"] == result["sources"]
    assert saved["sources"]["stock_basic"] == 0
    assert saved["sources"]["curated"] == len(module.CURATED)


def test_daily_update_cli_returns_failure_for_partial_maintenance(monkeypatch) -> None:
    from types import SimpleNamespace

    module = _load_script("daily_update_under_test", "scripts/ingestion/daily_update.py")
    captured = {}

    def fake_run_maintenance(settings, request, *, store):
        captured["request"] = request
        captured["store"] = store
        return SimpleNamespace(
            status="partial",
            legacy_payload={"stocks": [{"day": "20260105", "rows": 1}], "index": [], "etf": []},
        )

    from app.core.config import Settings

    monkeypatch.setattr(module, "get_settings", lambda: Settings())
    monkeypatch.setattr(module, "run_maintenance", fake_run_maintenance)

    exit_code = module.main(["--date", "20260105", "--force"])

    assert exit_code == 1
    assert captured["request"].workflow == "daily_update"
    assert captured["request"].options["date"] == "20260105"
    assert captured["request"].options["force"] is True


def test_daily_update_optional_handoff_without_ids_writes_no_receipt(tmp_path, monkeypatch) -> None:
    from types import SimpleNamespace

    from app.core.config import PathSettings, Settings

    module = _load_script("daily_update_handoff_without_ids", "scripts/ingestion/daily_update.py")
    module.ROOT = tmp_path / "project"
    settings = Settings(paths=PathSettings(
        data_dir=Path("configured-data"), result_dir=tmp_path / "results",
    ))
    monkeypatch.setattr(module, "get_settings", lambda: settings)
    monkeypatch.setattr(module, "run_maintenance", lambda *_args, **_kwargs: SimpleNamespace(
        status="success", legacy_payload={"stocks": [], "index": [], "etf": []},
    ))

    handoff = tmp_path / "task-handoff.json"
    assert module.main(["--task-handoff-file", str(handoff)]) == 0
    assert not handoff.exists(), "missing identities must not create a schedulable receipt"
