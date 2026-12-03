"""知行多空线 / 知行短期趋势线的计算与接口测试。"""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from app.indicators.calculators import (
    _calculate_zhixing_bull,
    _calculate_zhixing_trend,
)


def _frame(rows: int = 120) -> pd.DataFrame:
    dates = [date(2024, 1, 1) + timedelta(days=index) for index in range(rows)]
    close = [10.0 + index * 0.1 for index in range(rows)]
    return pd.DataFrame(
        {
            "trade_date": [item.strftime("%Y%m%d") for item in dates],
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": [1000] * rows,
            "amount": [10000.0] * rows,
        }
    )


def test_zhixing_bull_default_windows() -> None:
    data = _frame()
    series, warnings = _calculate_zhixing_bull(data, {})
    assert warnings == []
    assert series[0].id == "zhixing-bull"
    assert series[0].color == "#f5c542"
    expected = (
        data["close"].rolling(5).mean()
        + data["close"].rolling(10).mean()
        + data["close"].rolling(20).mean()
        + data["close"].rolling(60).mean()
    ) / 4
    last = series[0].points[-1]["value"]
    assert last == pytest.approx(round(float(expected.iloc[-1]), 6), abs=1e-6)
    # 前 59 根不足 60 日均线，应当是空值
    assert series[0].points[58]["value"] is None


def test_zhixing_bull_custom_windows() -> None:
    data = _frame()
    series, _ = _calculate_zhixing_bull(data, {"m1": 3, "m2": 6, "m3": 9, "m4": 12})
    expected = (
        data["close"].rolling(3).mean()
        + data["close"].rolling(6).mean()
        + data["close"].rolling(9).mean()
        + data["close"].rolling(12).mean()
    ) / 4
    assert series[0].points[-1]["value"] == pytest.approx(round(float(expected.iloc[-1]), 6), abs=1e-6)
    assert series[0].points[11]["value"] is not None


def test_zhixing_trend_is_double_ema() -> None:
    data = _frame()
    series, warnings = _calculate_zhixing_trend(data, {})
    assert warnings == []
    assert series[0].id == "zhixing-trend"
    assert series[0].color == "#eef4ff"
    expected = data["close"].ewm(span=10, adjust=False).mean().ewm(span=10, adjust=False).mean()
    assert series[0].points[-1]["value"] == pytest.approx(round(float(expected.iloc[-1]), 6), abs=1e-6)


def _client(tmp_path):
    from fastapi.testclient import TestClient

    from app.core.config import PathSettings, Settings, get_settings
    from app.main import create_app

    data_dir = tmp_path / "data"
    bars_dir = data_dir / "index" / "daily" / "code=000001.SH"
    bars_dir.mkdir(parents=True)
    frame = _frame(140)
    for extra in ("adj_factor",):
        frame[extra] = 1.0
    frame.to_parquet(bars_dir / "data.parquet", index=False)
    settings = Settings(paths=PathSettings(data_dir=data_dir, result_dir=tmp_path / "results"))
    get_settings.cache_clear()
    return TestClient(create_app(settings)), data_dir


def test_chart_data_returns_zhixing_overlays(tmp_path) -> None:
    client, _ = _client(tmp_path)
    response = client.post(
        "/chart/data",
        json={
            "asset": {"asset_type": "index", "code": "000001.SH"},
            "frequency": "daily",
            "overlays": [{"id": "zhixing-bull", "params": {}}, {"id": "zhixing-trend", "params": {}}],
            "panes": [],
            "bars": 30,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    overlays = {item["id"]: item for item in body["overlays"]}
    assert set(overlays) == {"zhixing-bull", "zhixing-trend"}
    bull = overlays["zhixing-bull"]["series"][0]
    trend = overlays["zhixing-trend"]["series"][0]
    assert bull["color"] == "#f5c542"
    assert trend["color"] == "#eef4ff"
    assert bull["scale"] == "price"
    # 截尾到 30 根后，多空线不得因为预热丢失而全是空值
    assert any(point["value"] is not None for point in bull["points"])
    assert len(bull["points"]) == 30
