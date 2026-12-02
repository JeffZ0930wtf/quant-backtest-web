"""自定义指标：表达式引擎 + /chart/data 的 custom/bars 契约。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.core.config import PathSettings, Settings
from app.data.storage.parquet_store import MarketDataStore
from app.indicators.expression import ExpressionError, compute
from app.main import create_app


def _frame(count: int = 40) -> pd.DataFrame:
    closes = np.arange(count, dtype=float) + 10.0
    return pd.DataFrame(
        {
            "trade_date": [f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}" for i in range(count)],
            "open": closes - 0.2,
            "high": closes + 1.0,
            "low": closes - 1.0,
            "close": closes,
            "volume": np.full(count, 1000.0),
            "amount": closes * 1000.0,
        }
    )


# ---------------------------------------------------------------- 表达式引擎


def test_expression_matches_hand_computed_values() -> None:
    data = _frame(20)
    last = float(data["close"].iloc[-1])  # 29.0

    assert float(compute("MA(close,5)", data).iloc[-1]) == pytest.approx(last - 2.0)
    assert float(compute("close/MA(close,10)-1", data).iloc[-1]) == pytest.approx(
        last / (last - 4.5) - 1
    )
    assert float(compute("REF(close,2)", data).iloc[-1]) == pytest.approx(last - 2.0)
    assert float(compute("SUM(volume,3)", data).iloc[-1]) == pytest.approx(3000.0)
    assert float(compute("MAX(close,open)", data).iloc[-1]) == pytest.approx(last)
    assert float(compute("-close^2", data).iloc[-1]) == pytest.approx(-(last**2))
    assert float(compute("ROC(close,4)", data).iloc[-1]) == pytest.approx(
        (last / (last - 4) - 1) * 100
    )


def test_expression_accepts_params_and_aliases() -> None:
    data = _frame(20)
    # 参数名参与表达式；vol 是 volume 的别名
    value = compute("MA(close,n)/MA(vol,1)*1000", data, {"n": 3}).iloc[-1]
    assert value == pytest.approx(float(data["close"].iloc[-3:].mean()))


def test_expression_warmup_is_nan_not_zero() -> None:
    series = compute("MA(close,5)", _frame(20))
    assert series.iloc[:4].isna().all()
    assert series.iloc[4:].notna().all()


@pytest.mark.parametrize(
    "expression",
    [
        "__import__('os')",
        "close ** 2",
        "MA(close)",
        "MA(close,0)",
        "MA(close,10000)",
        "unknown_column + 1",
        "1 +",
        "(close",
        "",
        "close" * 1 + "+1" * 401,
    ],
)
def test_expression_rejects_bad_input(expression: str) -> None:
    with pytest.raises(ExpressionError):
        compute(expression, _frame(10))


def test_expression_rejects_oversized_window() -> None:
    with pytest.raises(ExpressionError) as excinfo:
        compute("MA(close,501)", _frame(10))
    assert "1..500" in str(excinfo.value)


# ---------------------------------------------------------------- API 契约


def _write_bars(data_dir, count: int = 40) -> None:
    frame = _frame(count)
    frame = frame.rename(columns={"volume": "vol"})
    frame.insert(0, "ts_code", "000001.SZ")
    frame["trade_date"] = frame["trade_date"].str.replace("-", "")
    MarketDataStore(data_dir).write_daily_bars(frame, asset_type="stock", code="000001.SZ")


def _chart_payload(**extra: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "asset": {"asset_type": "stock", "code": "000001.SZ"},
        "frequency": "daily",
        "adjust": "none",
        "overlays": [],
        "panes": [],
    }
    payload.update(extra)
    return payload


def _client(tmp_path) -> TestClient:
    settings = Settings(
        paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results")
    )
    _write_bars(settings.paths.data_dir)
    return TestClient(create_app(settings))


def test_custom_overlay_and_pane_are_returned(tmp_path) -> None:
    client = _client(tmp_path)
    response = client.post(
        "/chart/data",
        json=_chart_payload(
            custom=[
                {
                    "key": "bias60",
                    "label": "乖离率",
                    "expression": "close/MA(close,10)-1",
                    "location": "overlay",
                    "color": "#f0a020",
                },
                {
                    "key": "kdz",
                    "label": "KDJ 简化",
                    "expression": "(close-LLV(low,5))/(HHV(high,5)-LLV(low,5))*100",
                    "location": "pane",
                },
            ]
        ),
    )

    assert response.status_code == 200
    body = response.json()
    assert [item["id"] for item in body["overlays"]] == ["custom:bias60"]
    assert [item["id"] for item in body["panes"]] == ["custom:kdz"]
    overlay = body["overlays"][0]["series"][0]
    assert overlay["label"] == "乖离率"
    assert overlay["scale"] == "price"
    assert overlay["color"] == "#f0a020"
    pane = body["panes"][0]["series"][0]
    assert pane["scale"] == "independent"
    assert body["meta"]["custom_count"] == 2


def test_custom_indicator_failure_becomes_warning(tmp_path) -> None:
    client = _client(tmp_path)
    response = client.post(
        "/chart/data",
        json=_chart_payload(
            custom=[
                {"key": "good", "expression": "close*2", "location": "overlay"},
                {"key": "bad", "expression": "MA(close,9999)", "location": "pane"},
            ]
        ),
    )

    assert response.status_code == 200
    body = response.json()
    assert [item["id"] for item in body["overlays"]] == ["custom:good"]
    assert body["panes"] == []
    assert any("bad" in warning or "计算失败" in warning for warning in body["warnings"])


def test_custom_indicator_can_use_params(tmp_path) -> None:
    client = _client(tmp_path)
    response = client.post(
        "/chart/data",
        json=_chart_payload(
            custom=[
                {
                    "key": "scaled",
                    "label": "n 日均线",
                    "expression": "MA(close,n)",
                    "params": {"n": 3},
                }
            ]
        ),
    )

    assert response.status_code == 200
    points = response.json()["overlays"][0]["series"][0]["points"]
    assert points[-1]["value"] == pytest.approx(float(_frame(40)["close"].iloc[-3:].mean()))


def test_custom_indicator_rejects_duplicate_keys(tmp_path) -> None:
    client = _client(tmp_path)
    response = client.post(
        "/chart/data",
        json=_chart_payload(
            custom=[
                {"key": "same", "expression": "close"},
                {"key": "same", "expression": "open"},
            ]
        ),
    )
    assert response.status_code == 422


def test_custom_indicator_rejects_bad_key(tmp_path) -> None:
    client = _client(tmp_path)
    response = client.post(
        "/chart/data",
        json=_chart_payload(custom=[{"key": "a b", "expression": "close"}]),
    )
    assert response.status_code == 422


def test_bars_slices_tail_without_losing_warmup(tmp_path) -> None:
    """只要最后 5 根 bar，但 MA10 必须已经算好（不是 4 个空洞）。"""
    client = _client(tmp_path)
    response = client.post(
        "/chart/data",
        json=_chart_payload(
            bars=5,
            overlays=[{"id": "ma", "params": {"windows": [10]}}],
        ),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["meta"]["total_bars"] == 40
    assert body["meta"]["bars_returned"] == 5
    assert len(body["candles"]) == 5
    points = body["overlays"][0]["series"][0]["points"]
    assert len(points) == 5
    assert all(point["value"] is not None for point in points)
    assert body["start_date"] == body["candles"][0]["trade_date"]


def test_omitting_dates_uses_local_full_range(tmp_path) -> None:
    client = _client(tmp_path)
    response = client.post("/chart/data", json=_chart_payload())

    assert response.status_code == 200
    body = response.json()
    assert body["meta"]["total_bars"] == 40
    assert body["start_date"] == "20260101"
