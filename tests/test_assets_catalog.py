"""标的目录与设置接口的冒烟测试（不依赖 tushare 网络）。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.assets import catalog as catalog_module
from app.core.config import PathSettings, Settings
from app.main import create_app


def make_app(tmp_path: Path, monkeypatch) -> TestClient:
    settings = Settings()
    settings.paths = PathSettings(
        data_dir=tmp_path / "data",
        result_dir=tmp_path / "results",
        log_dir=tmp_path / "logs",
        duckdb_meta_path=tmp_path / "meta.duckdb",
    )
    settings.scheduler.enabled = False
    app = create_app(settings)
    return TestClient(app)


def test_catalog_reads_names_and_scores() -> None:
    cat = catalog_module.catalog()
    assert cat, "data/asset_names.json 缺失，请先跑 scripts/build_asset_names.py"
    meta = cat.get("512100.SH")
    assert meta is not None
    assert "中证1000" in meta.name
    assert meta.label == f"{meta.name}（512100.SH）"
    assert meta.initials.startswith("zz1000")
    assert catalog_module.normalize_code("etf:512100.SH") == "512100.SH"
    assert catalog_module.normalize_code("512100") == "512100.SH"
    assert catalog_module.normalize_code("000001") == "000001.SZ"


def test_search_ranks_code_initials_and_name() -> None:
    by_code = catalog_module.search("512100", limit=5)
    assert by_code and by_code[0]["code"] == "512100.SH"

    by_initials = catalog_module.search("zz1000", limit=5)
    assert by_initials and by_initials[0]["code"] in {"512100.SH", "000852.SH"}

    by_name = catalog_module.search("平安银行", limit=5)
    assert by_name and by_name[0]["code"] == "000001.SZ"
    assert by_name[0]["label"] == "平安银行（000001.SZ）"

    assert catalog_module.search("", limit=5) == []


def test_assets_endpoints(tmp_path: Path, monkeypatch) -> None:
    client = make_app(tmp_path, monkeypatch)

    resp = client.get("/assets/search", params={"q": "gzmt"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] >= 1
    assert body["items"][0]["code"] == "600519.SH"

    resp = client.get("/assets/resolve", params={"codes": "512100.SH,999999.SZ"})
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert "中证1000ETF" in items["512100.SH"]["label"]
    assert items["999999.SZ"]["label"] == "999999.SZ"

    resp = client.get("/assets/catalog")
    assert resp.status_code == 200
    assert resp.json()["count"] > 1000


def test_settings_masks_token_and_persists(tmp_path: Path, monkeypatch) -> None:
    client = make_app(tmp_path, monkeypatch)

    resp = client.get("/settings")
    assert resp.status_code == 200
    body = resp.json()
    assert "tushare" in body and "scheduler" in body
    assert "token" not in body["tushare"], "不得回显完整 token"

    monkeypatch.setattr(
        "app.api.routes.settings.write_secrets",
        lambda patch, path=None: {"tushare_token": patch.get("tushare_token", "")},
    )
    resp = client.put("/settings", json={"tushare_token": "abc123456789"})
    assert resp.status_code == 200
    assert resp.json()["tushare"]["token_masked"].endswith("6789")
    assert resp.json()["tushare"]["has_token"] is True


def test_settings_scheduler_toggle_is_idempotent(tmp_path: Path, monkeypatch) -> None:
    """回归：PUT /settings 曾因同步路由里调 AsyncIOScheduler.start() 抛 500。"""

    client = make_app(tmp_path, monkeypatch)
    calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(
        "app.api.routes.settings.start_scheduler",
        lambda settings: calls.append(("start", settings)),
    )
    monkeypatch.setattr("app.api.routes.settings.stop_scheduler", lambda: calls.append(("stop",)))
    monkeypatch.setattr(
        "app.api.routes.settings.write_secrets",
        lambda patch, path=None: dict(patch),
    )

    for _ in range(2):
        resp = client.put("/settings", json={"scheduler_enabled": True})
        assert resp.status_code == 200, resp.text
        assert resp.json()["scheduler"]["enabled"] is True

    resp = client.put("/settings", json={"scheduler_enabled": False})
    assert resp.status_code == 200
    assert resp.json()["scheduler"]["enabled"] is False
    assert calls == [
        ("start", client.app.state.settings),
        ("start", client.app.state.settings),
        ("stop",),
    ]
