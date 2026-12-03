from __future__ import annotations

import pandas as pd
from fastapi.testclient import TestClient

from app.core.config import PathSettings, Settings
from app.data.storage.parquet_store import MarketDataStore
from app.main import create_app


def test_chart_indicators_returns_indicator_contract() -> None:
    client = TestClient(create_app())

    response = client.get("/chart/indicators")

    assert response.status_code == 200
    definitions = {item["id"]: item for item in response.json()}
    assert set(definitions) == {
        "ma",
        "boll",
        "volume",
        "amount",
        "macd",
        "kdj",
        "zhixing-bull",
        "zhixing-trend",
    }
    assert definitions["ma"]["outputs"][0] == {
        "id": "ma5",
        "label": "MA5",
        "type": "line",
        "scale": "price",
    }
    assert definitions["boll"]["outputs"] == [
        {"id": "upper", "label": "UPPER", "type": "line", "scale": "price"},
        {"id": "mid", "label": "MID", "type": "line", "scale": "price"},
        {"id": "lower", "label": "LOWER", "type": "line", "scale": "price"},
    ]


def test_chart_data_returns_candles_indicators_meta_and_warnings(tmp_path) -> None:
    data_dir = tmp_path / "data"
    _write_bars(data_dir)
    client = TestClient(create_app(Settings(paths=PathSettings(data_dir=data_dir, result_dir=tmp_path / "results"))))

    response = client.post(
        "/chart/data",
        json={
            "asset": {"asset_type": "stock", "code": "000001.SZ"},
            "start_date": "20260101",
            "end_date": "20260104",
            "frequency": "daily",
            "adjust": "none",
            "overlays": [
                {"id": "ma", "params": {"windows": [2]}},
                {"id": "boll", "params": {"window": 2, "std": 2}},
            ],
            "panes": [
                {"id": "volume", "params": {}},
                {"id": "amount", "params": {}},
                {"id": "macd", "params": {"fast": 2, "slow": 3, "signal": 2}},
            ],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["asset"] == {"asset_type": "stock", "code": "000001.SZ"}
    assert payload["start_date"] == "20260101"
    assert payload["end_date"] == "20260104"
    assert payload["frequency"] == "daily"
    assert payload["adjust"] == "none"
    assert payload["candles"][0] == {
        "trade_date": "20260101",
        "open": 10.0,
        "high": 10.5,
        "low": 9.8,
        "close": 10.2,
        "volume": 1000.0,
        "amount": 10200.0,
    }
    assert payload["overlays"][0]["series"][0]["id"] == "ma2"
    assert payload["overlays"][0]["series"][0]["scale"] == "price"
    assert payload["panes"][0]["series"][0]["id"] == "volume"
    assert payload["panes"][0]["series"][0]["scale"] == "volume"
    assert payload["meta"]["data_count"] == 4
    assert payload["meta"]["indicator_count"] == 5
    assert payload["meta"]["source"] == "local"
    assert payload["meta"]["first_trade_date"] == "20260101"
    assert payload["meta"]["latest_trade_date"] == "20260104"
    assert payload["meta"]["visible_bars_hint"] == 60
    assert payload["meta"]["generated_at"].endswith("+00:00")
    assert payload["warnings"] == []


def test_chart_data_infers_local_date_range_when_dates_are_missing(tmp_path) -> None:
    data_dir = tmp_path / "data"
    _write_bars(data_dir)
    client = TestClient(create_app(Settings(paths=PathSettings(data_dir=data_dir, result_dir=tmp_path / "results"))))

    response = client.post(
        "/chart/data",
        json={
            "asset": {"asset_type": "stock", "code": "000001.SZ"},
            "frequency": "daily",
            "adjust": "none",
            "overlays": [{"id": "ma", "params": {"windows": [2]}}],
            "panes": [{"id": "volume", "params": {}}],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["start_date"] == "20260101"
    assert payload["end_date"] == "20260104"
    assert payload["meta"]["first_trade_date"] == "20260101"
    assert payload["meta"]["latest_trade_date"] == "20260104"


def test_chart_data_without_dates_requires_local_data(tmp_path) -> None:
    client = TestClient(create_app(Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))))

    response = client.post(
        "/chart/data",
        json={
            "asset": {"asset_type": "stock", "code": "000001.SZ"},
            "frequency": "daily",
            "adjust": "none",
            "overlays": [],
            "panes": [{"id": "volume", "params": {}}],
        },
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "No local market data found for 000001.SZ. Please sync data first."}


def test_chart_data_rejects_empty_date_strings(tmp_path) -> None:
    client = TestClient(create_app(Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))))

    response = client.post("/chart/data", json={**_chart_request(), "start_date": "", "end_date": ""})

    assert response.status_code == 422


def test_chart_data_returns_empty_amount_series_when_amount_is_missing(tmp_path) -> None:
    data_dir = tmp_path / "data"
    _write_bars(data_dir, include_amount=False)
    client = TestClient(create_app(Settings(paths=PathSettings(data_dir=data_dir, result_dir=tmp_path / "results"))))

    response = client.post("/chart/data", json=_chart_request(panes=[{"id": "amount", "params": {}}]))

    assert response.status_code == 200
    payload = response.json()
    assert payload["panes"][0]["id"] == "amount"
    assert payload["panes"][0]["series"][0]["points"] == []
    assert payload["warnings"] == ["amount field is missing; amount series returned empty"]


def test_chart_data_rejects_unknown_indicator_with_400(tmp_path) -> None:
    client = TestClient(create_app(Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))))

    response = client.post("/chart/data", json=_chart_request(overlays=[{"id": "missing", "params": {}}]))

    assert response.status_code == 400
    assert response.json() == {"detail": "Unknown indicator: missing"}


def test_chart_data_rejects_invalid_position_with_400(tmp_path) -> None:
    client = TestClient(create_app(Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))))

    response = client.post("/chart/data", json=_chart_request(overlays=[{"id": "volume", "params": {}}]))

    assert response.status_code == 400
    assert response.json() == {"detail": "Indicator volume cannot be used as overlay"}


def test_chart_data_rejects_duplicate_indicators_with_422(tmp_path) -> None:
    client = TestClient(create_app(Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))))

    response = client.post(
        "/chart/data",
        json=_chart_request(
            panes=[
                {"id": "volume", "params": {}},
                {"id": "volume", "params": {}},
            ]
        ),
    )

    assert response.status_code == 422
    assert "duplicate pane indicators are not allowed" in response.text


def test_chart_data_rejects_unsupported_scope_values_with_422(tmp_path) -> None:
    client = TestClient(create_app(Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))))

    response = client.post("/chart/data", json={**_chart_request(), "frequency": "weekly"})

    assert response.status_code == 422
    assert "frequency must be daily in phase 1" in response.text


def test_chart_data_reports_missing_local_data(tmp_path) -> None:
    client = TestClient(create_app(Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))))

    response = client.post("/chart/data", json=_chart_request())

    assert response.status_code == 404
    assert response.json() == {"detail": "No local market data found for 000001.SZ. Please sync data first."}


def _chart_request(
    *,
    overlays: list[dict[str, object]] | None = None,
    panes: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    return {
        "asset": {"asset_type": "stock", "code": "000001.SZ"},
        "start_date": "20260101",
        "end_date": "20260104",
        "frequency": "daily",
        "adjust": "none",
        "overlays": overlays if overlays is not None else [{"id": "ma", "params": {"windows": [2]}}],
        "panes": panes if panes is not None else [{"id": "volume", "params": {}}],
    }


def _write_bars(data_dir, *, include_amount: bool = True) -> None:
    rows = [
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260101",
            "open": 10.0,
            "high": 10.5,
            "low": 9.8,
            "close": 10.2,
            "vol": 1000.0,
            "amount": 10200.0,
        },
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260102",
            "open": 10.2,
            "high": 11.0,
            "low": 10.1,
            "close": 10.8,
            "vol": 2000.0,
            "amount": 21600.0,
        },
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260103",
            "open": 10.8,
            "high": 11.5,
            "low": 10.6,
            "close": 11.2,
            "vol": 3000.0,
            "amount": 33600.0,
        },
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260104",
            "open": 11.2,
            "high": 11.8,
            "low": 11.0,
            "close": 11.6,
            "vol": 4000.0,
            "amount": 46400.0,
        },
    ]
    frame = pd.DataFrame(rows)
    if not include_amount:
        frame = frame.drop(columns=["amount"])
    MarketDataStore(data_dir).write_daily_bars(frame, asset_type="stock", code="000001.SZ")
