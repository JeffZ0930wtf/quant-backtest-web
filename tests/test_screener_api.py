from __future__ import annotations

import pandas as pd
from fastapi.testclient import TestClient

from app.core.config import PathSettings, Settings
from app.data.storage.parquet_store import MarketDataStore
from app.main import create_app


def test_screener_run_returns_ranked_candidates(tmp_path) -> None:
    _write_screener_bars(tmp_path / "data")
    client = _client(tmp_path)

    response = client.post(
        "/screener/run",
        json={
            "trade_date": "20260103",
            "universe": {"type": "manual", "codes": ["000001", "600000"]},
            "indicators": [{"id": "ma", "params": {"windows": [2, 3]}}],
            "filters": [
                {"field": "ma2", "operator": ">", "field_ref": "ma3"},
                {"field": "amount", "operator": ">=", "value": 300000},
            ],
            "sort": [{"field": "amount", "direction": "desc"}],
            "limit": 10,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["trade_date"] == "20260103"
    assert payload["universe_count"] == 2
    assert payload["candidate_count"] == 1
    assert payload["results"][0]["asset"] == {"asset_type": "stock", "code": "000001.SZ"}
    assert payload["results"][0]["rank"] == 1
    assert payload["results"][0]["fields"]["ma2"] == 13.0
    assert payload["results"][0]["fields"]["ma3"] == 12.0
    assert payload["warnings"] == []


def test_screener_run_accepts_factor_request(tmp_path) -> None:
    _write_screener_bars(tmp_path / "data")
    client = _client(tmp_path)

    response = client.post(
        "/screener/run",
        json={
            "trade_date": "20260103",
            "universe": {"type": "manual", "codes": ["000001", "600000"]},
            "factors": [{"id": "return_pct", "kind": "window", "params": {"window": 2}, "alias": "ret2"}],
            "filters": [{"field": "ret2", "operator": ">", "value": 0.2}],
            "sort": [{"field": "ret2", "direction": "desc"}],
            "limit": 10,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["candidate_count"] == 1
    assert payload["results"][0]["asset"] == {"asset_type": "stock", "code": "000001.SZ"}
    assert payload["results"][0]["fields"]["ret2"] == 0.4


def test_screener_run_reads_daily_basic_factor(tmp_path) -> None:
    data_dir = tmp_path / "data"
    _write_screener_bars(data_dir)
    _write_daily_basic(data_dir)
    client = _client(tmp_path)

    response = client.post(
        "/screener/run",
        json={
            "trade_date": "20260103",
            "universe": {"type": "manual", "codes": ["000001", "600000"]},
            "factors": [{"id": "total_mv", "kind": "static"}],
            "filters": [{"field": "total_mv", "operator": "<", "value": 20000}],
            "sort": [{"field": "total_mv", "direction": "asc"}],
            "limit": 10,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["candidate_count"] == 1
    assert payload["results"][0]["asset"] == {"asset_type": "stock", "code": "000001.SZ"}
    assert payload["results"][0]["fields"]["total_mv"] == 15000.0
    assert payload["warnings"] == []


def test_screener_run_rejects_unknown_indicator_with_400(tmp_path) -> None:
    _write_screener_bars(tmp_path / "data")
    client = _client(tmp_path)

    response = client.post(
        "/screener/run",
        json={
            "trade_date": "20260103",
            "universe": {"type": "manual", "codes": ["000001"]},
            "indicators": [{"id": "missing", "params": {}}],
        },
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "Unknown indicator: missing"}


def test_screener_run_rejects_missing_filter_field_with_400(tmp_path) -> None:
    _write_screener_bars(tmp_path / "data")
    client = _client(tmp_path)

    response = client.post(
        "/screener/run",
        json={
            "trade_date": "20260103",
            "universe": {"type": "manual", "codes": ["000001"]},
            "filters": [{"field": "ma5", "operator": ">", "value": 10}],
        },
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "Screener field not found: ma5"}


def test_screener_run_rejects_all_a_without_stock_basic_with_400(tmp_path) -> None:
    client = _client(tmp_path)

    response = client.post(
        "/screener/run",
        json={
            "trade_date": "20260103",
            "universe": {"type": "all_a"},
            "filters": [{"field": "close", "operator": ">", "value": 0}],
        },
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "stock_basic is missing; sync stock basic first"}


def test_factors_preview_returns_limited_rows(tmp_path) -> None:
    _write_screener_bars(tmp_path / "data")
    client = _client(tmp_path)

    response = client.post(
        "/factors/preview",
        json={
            "trade_date": "20260103",
            "universe": {"type": "manual", "codes": ["000001", "600000"]},
            "factors": [{"id": "return_pct", "kind": "window", "params": {"window": 2}, "alias": "ret2"}],
            "limit": 1,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["trade_date"] == "20260103"
    assert payload["universe_count"] == 2
    assert payload["row_count"] == 2
    assert payload["returned_count"] == 1
    assert payload["fields"] == ["amount", "close", "high", "low", "open", "ret2", "trade_date", "volume"]
    assert payload["rows"][0]["asset"] == {"asset_type": "stock", "code": "000001.SZ"}
    assert payload["warnings"] == []


def test_factors_preview_reads_daily_basic_factor(tmp_path) -> None:
    data_dir = tmp_path / "data"
    _write_screener_bars(data_dir)
    _write_daily_basic(data_dir)
    client = _client(tmp_path)

    response = client.post(
        "/factors/preview",
        json={
            "trade_date": "20260103",
            "universe": {"type": "manual", "codes": ["000001", "600000"]},
            "factors": [{"id": "total_mv", "kind": "static"}],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["fields"] == ["amount", "close", "high", "low", "open", "total_mv", "trade_date", "volume"]
    assert payload["rows"][0]["fields"]["total_mv"] == 15000.0
    assert payload["rows"][1]["fields"]["total_mv"] == 25000.0
    assert payload["warnings"] == []


def test_factors_preview_reports_missing_daily_basic_once(tmp_path) -> None:
    _write_screener_bars(tmp_path / "data")
    client = _client(tmp_path)

    response = client.post(
        "/factors/preview",
        json={
            "trade_date": "20260103",
            "universe": {"type": "manual", "codes": ["000001"]},
            "factors": [{"id": "total_mv", "kind": "static"}],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["rows"][0]["fields"]["total_mv"] is None
    assert payload["warnings"] == ["No daily basic data on 20260103 for asset: stock:000001.SZ"]


def _client(tmp_path) -> TestClient:
    return TestClient(
        create_app(
            Settings(
                paths=PathSettings(
                    data_dir=tmp_path / "data",
                    result_dir=tmp_path / "results",
                )
            )
        )
    )


def _write_screener_bars(data_dir) -> None:
    store = MarketDataStore(data_dir)
    store.write_daily_bars(
        pd.DataFrame(
            [
                _bar("000001.SZ", "20260101", close=10.0, amount=100.0),
                _bar("000001.SZ", "20260102", close=12.0, amount=200.0),
                _bar("000001.SZ", "20260103", close=14.0, amount=300.0),
            ]
        ),
        asset_type="stock",
        code="000001.SZ",
    )
    store.write_daily_bars(
        pd.DataFrame(
            [
                _bar("600000.SH", "20260101", close=10.0, amount=300.0),
                _bar("600000.SH", "20260102", close=9.0, amount=400.0),
                _bar("600000.SH", "20260103", close=8.0, amount=500.0),
            ]
        ),
        asset_type="stock",
        code="600000.SH",
    )


def _write_daily_basic(data_dir) -> None:
    store = MarketDataStore(data_dir)
    store.write_daily_basic(
        pd.DataFrame([{"ts_code": "000001.SZ", "trade_date": "20260103", "total_mv": 15000.0}]),
        code="000001.SZ",
    )
    store.write_daily_basic(
        pd.DataFrame([{"ts_code": "600000.SH", "trade_date": "20260103", "total_mv": 25000.0}]),
        code="600000.SH",
    )


def _bar(ts_code: str, trade_date: str, *, close: float, amount: float) -> dict[str, float | str]:
    return {
        "ts_code": ts_code,
        "trade_date": trade_date,
        "open": close,
        "high": close + 0.5,
        "low": close - 0.5,
        "close": close,
        "vol": amount * 10,
        "amount": amount,
    }
