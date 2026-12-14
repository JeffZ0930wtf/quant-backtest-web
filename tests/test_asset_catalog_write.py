from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.assets import catalog as catalog_module


def _catalog_service_api():
    try:
        from app.assets.catalog_service import upsert_asset_metadata
    except ImportError as exc:
        pytest.fail(f"shared catalog write API should be available: {exc}")
    return upsert_asset_metadata


def _write_catalog(path: Path, payload: dict) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    path.write_bytes(data)
    return data


def test_replace_rebuild_preserves_benchmarks_and_custom_extras(tmp_path: Path, monkeypatch) -> None:
    upsert_asset_metadata = _catalog_service_api()
    catalog_path = tmp_path / "asset_names.json"
    _write_catalog(
        catalog_path,
        {
            "generated_at": "before",
            "sources": {"old": "source"},
            "custom_top_level": {"keep": True},
            "assets": {
                "000001.SZ": {
                    "name": "平安旧名",
                    "type": "stock",
                    "pinyin": "oldname",
                    "initials": "old",
                    "broker_id": "custom-stock",
                },
                "000002.SZ": {"name": "stale ordinary stock", "type": "stock"},
                "510300.SH": {
                    "name": "沪深300ETF",
                    "type": "etf",
                    "pinyin": "hushen300etf",
                    "initials": "hs300",
                    "benchmark_key": "hs300",
                },
                "000300.SH": {"name": "沪深300", "type": "index", "custom_weight": 2},
            },
        },
    )
    monkeypatch.setattr(catalog_module, "_catalog_path", lambda data_dir=None: catalog_path)

    result = upsert_asset_metadata(
        tmp_path,
        [
            {
                "ts_code": "sh.000001",
                "name": "平安银行",
                "asset_type": "STOCK",
                "pinyin": "pinganyinhang",
                "initials": "payh",
                "source": "stock_basic",
            }
        ],
        replace=True,
    )

    payload = json.loads(catalog_path.read_text(encoding="utf-8"))
    stock = payload["assets"]["000001.SZ"]
    assert stock["name"] == "平安银行"
    assert stock["type"] == "stock"
    assert stock["pinyin"] == "pinganyinhang"
    assert stock["initials"] == "payh"
    assert stock["broker_id"] == "custom-stock"
    assert stock["source"] == "stock_basic"
    assert "000002.SZ" not in payload["assets"]
    assert payload["assets"]["510300.SH"]["benchmark_key"] == "hs300"
    assert payload["assets"]["000300.SH"]["custom_weight"] == 2
    assert payload["sources"] == {"old": "source"}
    assert payload["custom_top_level"] == {"keep": True}
    assert result["added"] == 0
    assert result["updated"] == 1
    assert result["preserved"] == 2


def test_incremental_upsert_normalizes_identity_and_merges_deterministically(tmp_path: Path, monkeypatch) -> None:
    upsert_asset_metadata = _catalog_service_api()
    catalog_path = tmp_path / "asset_names.json"
    _write_catalog(
        catalog_path,
        {
            "assets": {
                "512100.SH": {
                    "name": "旧名",
                    "type": "etf",
                    "pinyin": "oldpin",
                    "initials": "old",
                    "custom_rank": 1,
                    "desk_tag": "preserve",
                }
            }
        },
    )
    monkeypatch.setattr(catalog_module, "_catalog_path", lambda data_dir=None: catalog_path)

    result = upsert_asset_metadata(
        tmp_path,
        [
            {
                "code": "etf:sh.512100",
                "name": "中证1000ETF",
                "asset_type": "ETF",
                "pinyin": "zhongzheng1000etf",
                "initials": "zz1000etf",
                "custom_rank": 2,
            },
            {"code": "600000", "name": "浦发银行", "type": "stock", "pinyin": "pufa"},
        ],
    )

    payload = json.loads(catalog_path.read_text(encoding="utf-8"))
    assert set(payload["assets"]) == {"512100.SH", "600000.SH"}
    assert payload["assets"]["512100.SH"] == {
        "name": "中证1000ETF",
        "type": "etf",
        "pinyin": "zhongzheng1000etf",
        "initials": "zz1000etf",
        "custom_rank": 2,
        "desk_tag": "preserve",
    }
    assert result["added"] == 1
    assert result["updated"] == 1


def test_catalog_load_and_search_see_successful_write_immediately(tmp_path: Path, monkeypatch) -> None:
    upsert_asset_metadata = _catalog_service_api()
    catalog_path = tmp_path / "asset_names.json"
    monkeypatch.setattr(catalog_module, "_catalog_path", lambda data_dir=None: catalog_path)
    catalog_module.invalidate_catalog_cache()

    assert catalog_module.catalog() == {}
    upsert_asset_metadata(
        tmp_path,
        [{"code": "000001.SZ", "name": "新银行", "type": "stock", "pinyin": "xinbank", "initials": "xb"}],
    )

    assert catalog_module.load_catalog(tmp_path)["000001.SZ"].name == "新银行"
    assert catalog_module.search("新银行", limit=5, data_dir=tmp_path)[0]["name"] == "新银行"
    assert catalog_module.search("xinbank", limit=5, data_dir=tmp_path)[0]["initials"] == "xb"


def test_failed_catalog_replace_keeps_old_json_byte_identical(tmp_path: Path, monkeypatch) -> None:
    upsert_asset_metadata = _catalog_service_api()
    import app.assets.catalog_service as catalog_service_module

    catalog_path = tmp_path / "asset_names.json"
    original_bytes = _write_catalog(
        catalog_path,
        {"generated_at": "before", "assets": {"000001.SZ": {"name": "旧名", "type": "stock"}}},
    )
    monkeypatch.setattr(catalog_module, "_catalog_path", lambda data_dir=None: catalog_path)
    monkeypatch.setattr(
        catalog_service_module.os,
        "replace",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("simulated replace failure")),
    )

    with pytest.raises(OSError, match="simulated replace failure"):
        upsert_asset_metadata(
            tmp_path,
            [{"code": "000001.SZ", "name": "new", "type": "stock"}],
        )

    assert catalog_path.read_bytes() == original_bytes
    assert catalog_module.load_catalog(tmp_path)["000001.SZ"].name == "旧名"
    assert not list(tmp_path.glob(".asset_names.json.*.tmp"))



def test_partial_pinyin_update_preserves_existing_name_and_type(tmp_path: Path, monkeypatch) -> None:
    upsert_asset_metadata = _catalog_service_api()
    catalog_path = tmp_path / "asset_names.json"
    _write_catalog(
        catalog_path,
        {"assets": {"512100.SH": {"name": "中证1000ETF", "type": "etf", "pinyin": "old", "initials": "zz1000"}}},
    )
    monkeypatch.setattr(catalog_module, "_catalog_path", lambda data_dir=None: catalog_path)

    upsert_asset_metadata(tmp_path, [{"code": "512100.SH", "pinyin": "newpin"}])

    entry = json.loads(catalog_path.read_text(encoding="utf-8"))["assets"]["512100.SH"]
    assert entry["name"] == "中证1000ETF"
    assert entry["type"] == "etf"
    assert entry["pinyin"] == "newpin"
    assert entry["initials"] == "zz1000"


@pytest.mark.parametrize(
    ("code", "asset_type", "old_name", "new_name"),
    [
        ("510300.SH", "etf", "沪深300ETF旧名", "沪深300ETF新名"),
        ("000300.SH", "index", "沪深300指数旧名", "沪深300指数新名"),
    ],
)
def test_name_only_update_preserves_existing_nonstock_type(
    tmp_path: Path,
    monkeypatch,
    code: str,
    asset_type: str,
    old_name: str,
    new_name: str,
) -> None:
    upsert_asset_metadata = _catalog_service_api()
    catalog_path = tmp_path / "asset_names.json"
    _write_catalog(catalog_path, {"assets": {code: {"name": old_name, "type": asset_type}}})
    monkeypatch.setattr(catalog_module, "_catalog_path", lambda data_dir=None: catalog_path)

    upsert_asset_metadata(tmp_path, [{"code": code, "name": new_name}])

    entry = json.loads(catalog_path.read_text(encoding="utf-8"))["assets"][code]
    assert entry["name"] == new_name
    assert entry["type"] == asset_type


def test_repeated_partial_records_merge_supplied_fields_in_order(tmp_path: Path, monkeypatch) -> None:
    upsert_asset_metadata = _catalog_service_api()
    catalog_path = tmp_path / "asset_names.json"
    _write_catalog(
        catalog_path,
        {"assets": {"512100.SH": {"name": "旧名", "type": "etf", "initials": "zz", "desk_tag": "keep"}}},
    )
    monkeypatch.setattr(catalog_module, "_catalog_path", lambda data_dir=None: catalog_path)

    upsert_asset_metadata(
        tmp_path,
        [
            {"code": "etf:sh.512100", "name": "首条名称"},
            {"ts_code": "512100.SH", "pinyin": "laterpin"},
        ],
    )

    entry = json.loads(catalog_path.read_text(encoding="utf-8"))["assets"]["512100.SH"]
    assert entry["name"] == "首条名称"
    assert entry["type"] == "etf"
    assert entry["pinyin"] == "laterpin"
    assert entry["initials"] == "zz"
    assert entry["desk_tag"] == "keep"


def test_new_metadata_entry_receives_defaults_after_merge(tmp_path: Path, monkeypatch) -> None:
    upsert_asset_metadata = _catalog_service_api()
    catalog_path = tmp_path / "asset_names.json"
    monkeypatch.setattr(catalog_module, "_catalog_path", lambda data_dir=None: catalog_path)

    upsert_asset_metadata(tmp_path, [{"code": "600000"}])

    entry = json.loads(catalog_path.read_text(encoding="utf-8"))["assets"]["600000.SH"]
    assert entry == {"name": "600000.SH", "type": "stock"}
