"""0AMV 副图接口测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app


def test_amv_series_returns_points() -> None:
    client = TestClient(create_app())
    response = client.get("/amv/series")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] > 2000
    point = body["points"][-1]
    assert set(point) == {"trade_date", "value", "ma", "pct"}
    assert len(point["trade_date"]) == 8
    assert point["value"] > 0
    assert body["last"]["trade_date"] == point["trade_date"]


def test_amv_series_range_and_ma() -> None:
    client = TestClient(create_app())
    response = client.get("/amv/series", params={"start": "20240101", "end": "20241231", "ma": 20})
    assert response.status_code == 200
    body = response.json()
    assert body["ma"] == 20
    assert body["start"] >= "20240101"
    assert body["end"] <= "20241231"
    assert 200 < body["count"] < 300
    assert body["points"][0]["ma"] is not None


def test_amv_series_rejects_bad_dates() -> None:
    client = TestClient(create_app())
    response = client.get("/amv/series", params={"start": "2024-13-99"})
    assert response.status_code == 400
    assert "YYYYMMDD" in response.json()["detail"]


def test_trade_analysis_reports_holding_days() -> None:
    from app.backtest.analysis import analyze_trades
    from app.market.scope import AssetRef, AssetType
    from app.backtest.results_models import TradeRecord

    asset = AssetRef(asset_type=AssetType.STOCK, code="600000.SH")
    trades = [
        TradeRecord(
            trade_date="20200102",
            asset=asset,
            side="buy",
            price=10.0,
            quantity=100,
            amount=1000.0,
            fee=0.5,
            reason="signal",
        ),
        TradeRecord(
            trade_date="20200203",
            asset=asset,
            side="sell",
            price=11.0,
            quantity=100,
            amount=1100.0,
            fee=0.55,
            reason="ma_break",
        ),
    ]
    body = analyze_trades(trades)
    trip = body["best_trade"]
    assert trip["days"] == 32
    assert abs(trip["return_pct"] - 9.0) < 1.0 or trip["return_pct"] > 0
