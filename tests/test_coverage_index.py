from __future__ import annotations

import json

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.core.config import PathSettings, Settings
from app.data.coverage_index import CoverageIndex, scan_dataset
from app.data.storage.parquet_store import MarketDataStore
from app.main import create_app


def _bars(code: str, start: str, end: str, *, price: float = 10.0) -> pd.DataFrame:
    dates = pd.date_range(start, end, freq="D")
    frame = pd.DataFrame(
        {
            "trade_date": [item.strftime("%Y%m%d") for item in dates],
            "open": price,
            "high": price + 0.5,
            "low": price - 0.5,
            "close": price + 0.1,
            "volume": 1000.0,
            "amount": 10000.0,
        }
    )
    return frame


def _store(tmp_path) -> MarketDataStore:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(_bars("000001.SZ", "20260102", "20260106"), asset_type="stock", code="000001.SZ")
    store.write_daily_bars(_bars("600000.SH", "20260105", "20260120"), asset_type="stock", code="600000.SH")
    return store


def test_scan_dataset_reads_start_end_and_bars(tmp_path) -> None:
    _store(tmp_path)

    rows = {item.code: item for item in scan_dataset(tmp_path, "stock")}

    assert set(rows) == {"000001.SZ", "600000.SH"}
    assert rows["000001.SZ"].start == "20260102"
    assert rows["000001.SZ"].end == "20260106"
    assert rows["000001.SZ"].bars == 5
    assert rows["600000.SH"].start == "20260105"
    assert rows["600000.SH"].end == "20260120"
    assert rows["000001.SZ"].bytes > 0


def test_summary_and_query_paginate_and_filter(tmp_path) -> None:
    _store(tmp_path)
    index = CoverageIndex(tmp_path)
    payload = index.load()

    summary = index.summary(payload, "stock")
    assert summary["assets"] == 2
    assert summary["start"] == "20260102"
    assert summary["end"] == "20260120"
    assert summary["bars"] == 21  # 5 + 16

    page = index.query(payload, asset_type="stock", limit=1, offset=0)
    assert page["total"] == 2
    assert len(page["rows"]) == 1
    assert page["rows"][0]["code"] == "000001.SZ"

    filtered = index.query(payload, asset_type="stock", keyword="600000")
    assert filtered["total"] == 1
    assert filtered["rows"][0]["code"] == "600000.SH"

    by_bars = index.query(payload, asset_type="stock", order="bars", descending=True)
    assert by_bars["rows"][0]["code"] == "600000.SH"


def test_cache_rebuilds_after_new_file(tmp_path) -> None:
    store = _store(tmp_path)
    index = CoverageIndex(tmp_path)
    assert index.summary(index.load(), "stock")["assets"] == 2
    assert index.cache_path.exists()

    store.write_daily_bars(_bars("300750.SZ", "20260102", "20260103"), asset_type="stock", code="300750.SZ")

    # 没有 refresh，但目录文件数变了，签名不一致 → 自动重建
    assert index.summary(index.load(), "stock")["assets"] == 3


def test_unknown_asset_type_returns_empty_not_error(tmp_path) -> None:
    _store(tmp_path)
    index = CoverageIndex(tmp_path)
    payload = index.load()

    assert index.summary(payload, "future")["assets"] == 0
    assert index.query(payload, asset_type="future")["total"] == 0


def test_api_returns_summary_and_rows(tmp_path) -> None:
    _store(tmp_path)
    app = create_app(Settings(paths=PathSettings(data_dir=tmp_path)))

    response = TestClient(app).get("/data/coverage?asset_type=stock&limit=10")

    assert response.status_code == 200
    payload = response.json()
    assert payload["asset_type"] == "stock"
    assert payload["summary"]["assets"] == 2
    assert payload["total"] == 2
    first = payload["rows"][0]
    assert {"code", "name", "start", "end", "bars", "bytes"} <= set(first)
    assert first["start"] <= first["end"]

    bad = TestClient(app).get("/data/coverage?asset_type=crypto")
    assert bad.status_code == 400
    assert "不支持的资产类型" in bad.json()["detail"]


def test_api_keyword_filter(tmp_path) -> None:
    _store(tmp_path)
    app = create_app(Settings(paths=PathSettings(data_dir=tmp_path)))

    response = TestClient(app).get("/data/coverage?asset_type=stock&q=600000")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 1
    assert payload["rows"][0]["code"] == "600000.SH"


def test_names_come_from_catalog_and_support_chinese_search(tmp_path) -> None:
    _store(tmp_path)
    (tmp_path / "asset_names.json").write_text(
        json.dumps(
            {
                "generated_at": "2026-12-01T00:00:00",
                "assets": {
                    "000001.SZ": {"name": "平安银行", "type": "stock"},
                    "600000.SH": {"name": "浦发银行", "type": "stock"},
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    index = CoverageIndex(tmp_path)
    payload = index.load()

    assert index.query(payload, asset_type="stock", keyword="600000")["rows"][0]["name"] == "浦发银行"
    assert index.query(payload, asset_type="stock", keyword="平安")["total"] == 1
    assert index.query(payload, asset_type="stock", keyword="浦发银行")["total"] == 1
