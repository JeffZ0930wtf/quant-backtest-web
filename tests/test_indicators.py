from __future__ import annotations

import pandas as pd

from app.indicators.calculators import calculate_indicator
from app.indicators.registry import get_indicator_definition, list_indicator_definitions


def test_indicator_registry_exposes_default_outputs_with_scale() -> None:
    definitions = {definition.id: definition for definition in list_indicator_definitions()}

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
    assert definitions["ma"].outputs[0].model_dump() == {
        "id": "ma5",
        "label": "MA5",
        "type": "line",
        "scale": "price",
    }
    assert definitions["macd"].outputs[-1].model_dump() == {
        "id": "macd",
        "label": "MACD",
        "type": "histogram",
        "scale": "independent",
    }


def test_ma_outputs_dynamic_series_ids_from_requested_windows() -> None:
    data = _bars()

    result = calculate_indicator(get_indicator_definition("ma"), data, {"windows": [2, 4]})

    assert [series.id for series in result.series] == ["ma2", "ma4"]
    assert result.series[0].points == [
        {"trade_date": "20260101", "value": None},
        {"trade_date": "20260102", "value": 10.5},
        {"trade_date": "20260103", "value": 11.5},
        {"trade_date": "20260104", "value": 12.5},
    ]


def test_volume_normalizes_vol_field_to_volume_series() -> None:
    data = _bars()

    result = calculate_indicator(get_indicator_definition("volume"), data, {})

    assert result.series[0].id == "volume"
    assert result.series[0].scale == "volume"
    assert result.series[0].points[-1] == {"trade_date": "20260104", "value": 4000.0}


def test_amount_missing_returns_empty_points_and_warning() -> None:
    data = _bars().drop(columns=["amount"])

    result = calculate_indicator(get_indicator_definition("amount"), data, {})

    assert result.series[0].points == []
    assert result.warnings == ["amount field is missing; amount series returned empty"]


def test_macd_uses_adjust_false_output_contract() -> None:
    result = calculate_indicator(get_indicator_definition("macd"), _bars(), {"fast": 2, "slow": 3, "signal": 2})

    assert [series.id for series in result.series] == ["dif", "dea", "macd"]
    assert [series.scale for series in result.series] == ["independent", "independent", "independent"]
    assert result.series[0].points[-1]["value"] == 0.393519
    assert result.series[1].points[-1]["value"] == 0.342593
    assert result.series[2].points[-1]["value"] == 0.101852


def test_kdj_starts_k_and_d_from_50() -> None:
    result = calculate_indicator(get_indicator_definition("kdj"), _bars(), {"period": 3, "k": 3, "d": 3})

    assert [series.id for series in result.series] == ["k", "d", "j"]
    assert result.series[0].points[2]["value"] == 61.904762
    assert result.series[1].points[2]["value"] == 53.968254
    assert result.series[2].points[2]["value"] == 77.777778


def test_boll_returns_three_price_lines_without_band_type() -> None:
    result = calculate_indicator(get_indicator_definition("boll"), _bars(), {"window": 2, "std": 2})

    assert [(series.id, series.type, series.scale) for series in result.series] == [
        ("upper", "line", "price"),
        ("mid", "line", "price"),
        ("lower", "line", "price"),
    ]


def _bars() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "trade_date": "20260101",
                "open": 9.5,
                "high": 10.5,
                "low": 9.0,
                "close": 10.0,
                "vol": 1000.0,
                "amount": 10000.0,
            },
            {
                "trade_date": "20260102",
                "open": 10.5,
                "high": 11.5,
                "low": 10.0,
                "close": 11.0,
                "vol": 2000.0,
                "amount": 22000.0,
            },
            {
                "trade_date": "20260103",
                "open": 11.5,
                "high": 12.5,
                "low": 11.0,
                "close": 12.0,
                "vol": 3000.0,
                "amount": 36000.0,
            },
            {
                "trade_date": "20260104",
                "open": 12.5,
                "high": 13.5,
                "low": 12.0,
                "close": 13.0,
                "vol": 4000.0,
                "amount": 52000.0,
            },
        ]
    )
