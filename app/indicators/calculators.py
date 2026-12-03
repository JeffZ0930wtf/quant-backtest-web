from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pandas as pd

from app.indicators.expression import ExpressionError, compute as compute_expression
from app.indicators.models import (
    CustomIndicatorRequest,
    IndicatorDefinition,
    IndicatorResult,
    IndicatorSeries,
)


AMOUNT_MISSING_WARNING = "amount field is missing; amount series returned empty"


def calculate_custom_indicator(
    request: CustomIndicatorRequest,
    data: pd.DataFrame,
) -> IndicatorResult:
    """执行用户自定义表达式，失败抛 ExpressionError（由路由转成 warning）。"""
    values = compute_expression(request.expression, data, request.params)
    label = (request.label or request.key).strip() or request.key
    scale = request.scale or ("price" if request.location == "overlay" else "independent")
    return IndicatorResult(
        id=f"custom:{request.key}",
        name=label,
        series=[
            IndicatorSeries(
                id=f"custom:{request.key}",
                label=label,
                type=request.type,
                scale=scale,
                points=_points(data, values),
                color=request.color,
            )
        ],
        warnings=[],
    )


def calculate_custom_indicators(
    requests: list[CustomIndicatorRequest],
    data: pd.DataFrame,
) -> tuple[list[IndicatorResult], list[str]]:
    results: list[IndicatorResult] = []
    warnings: list[str] = []
    for request in requests:
        try:
            results.append(calculate_custom_indicator(request, data))
        except ExpressionError as exc:
            warnings.append(f"自定义指标「{request.label or request.key}」计算失败：{exc}")
    return results, warnings



def calculate_indicator(
    definition: IndicatorDefinition,
    data: pd.DataFrame,
    params: dict[str, Any],
) -> IndicatorResult:
    merged_params = {**definition.default_params, **params}
    calculators = {
        "ma": _calculate_ma,
        "boll": _calculate_boll,
        "volume": _calculate_volume,
        "amount": _calculate_amount,
        "macd": _calculate_macd,
        "kdj": _calculate_kdj,
        "zhixing-bull": _calculate_zhixing_bull,
        "zhixing-trend": _calculate_zhixing_trend,
    }
    series, warnings = calculators[definition.id](data, merged_params)
    return IndicatorResult(id=definition.id, name=definition.name, series=series, warnings=warnings)


def _calculate_ma(data: pd.DataFrame, params: dict[str, Any]) -> tuple[list[IndicatorSeries], list[str]]:
    windows = _int_list(params["windows"], "windows")
    close = _required_numeric(data, "close")
    return (
        [
            IndicatorSeries(
                id=f"ma{window}",
                label=f"MA{window}",
                type="line",
                scale="price",
                points=_points(data, close.rolling(window=window).mean()),
            )
            for window in windows
        ],
        [],
    )


def _calculate_volume(data: pd.DataFrame, params: dict[str, Any]) -> tuple[list[IndicatorSeries], list[str]]:
    del params
    field = "volume" if "volume" in data.columns else "vol"
    volume = _required_numeric(data, field)
    return (
        [
            IndicatorSeries(
                id="volume",
                label="成交量",
                type="bar",
                scale="volume",
                points=_points(data, volume),
            )
        ],
        [],
    )


def _calculate_amount(data: pd.DataFrame, params: dict[str, Any]) -> tuple[list[IndicatorSeries], list[str]]:
    del params
    if "amount" not in data.columns:
        return (
            [
                IndicatorSeries(
                    id="amount",
                    label="成交额",
                    type="bar",
                    scale="amount",
                    points=[],
                )
            ],
            [AMOUNT_MISSING_WARNING],
        )
    amount = _required_numeric(data, "amount")
    return (
        [
            IndicatorSeries(
                id="amount",
                label="成交额",
                type="bar",
                scale="amount",
                points=_points(data, amount),
            )
        ],
        [],
    )


def _calculate_macd(data: pd.DataFrame, params: dict[str, Any]) -> tuple[list[IndicatorSeries], list[str]]:
    fast = _positive_int(params["fast"], "fast")
    slow = _positive_int(params["slow"], "slow")
    signal = _positive_int(params["signal"], "signal")
    close = _required_numeric(data, "close")
    ema_fast = close.ewm(span=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, adjust=False).mean()
    dif = ema_fast - ema_slow
    dea = dif.ewm(span=signal, adjust=False).mean()
    macd = 2 * (dif - dea)
    return (
        [
            IndicatorSeries(id="dif", label="DIF", type="line", scale="independent", points=_points(data, dif)),
            IndicatorSeries(id="dea", label="DEA", type="line", scale="independent", points=_points(data, dea)),
            IndicatorSeries(
                id="macd",
                label="MACD",
                type="histogram",
                scale="independent",
                points=_points(data, macd),
            ),
        ],
        [],
    )


def _calculate_kdj(data: pd.DataFrame, params: dict[str, Any]) -> tuple[list[IndicatorSeries], list[str]]:
    period = _positive_int(params["period"], "period")
    k_period = _positive_int(params["k"], "k")
    d_period = _positive_int(params["d"], "d")
    high = _required_numeric(data, "high")
    low = _required_numeric(data, "low")
    close = _required_numeric(data, "close")

    lowest_low = low.rolling(window=period).min()
    highest_high = high.rolling(window=period).max()
    denominator = highest_high - lowest_low
    rsv = ((close - lowest_low) / denominator * 100).where(denominator != 0)

    k_values: list[float | None] = []
    d_values: list[float | None] = []
    previous_k = 50.0
    previous_d = 50.0
    for value in rsv:
        if pd.isna(value):
            k_values.append(None)
            d_values.append(None)
            continue
        previous_k = ((k_period - 1) / k_period) * previous_k + float(value) / k_period
        previous_d = ((d_period - 1) / d_period) * previous_d + previous_k / d_period
        k_values.append(previous_k)
        d_values.append(previous_d)

    k_series = pd.Series(k_values, index=data.index, dtype="float64")
    d_series = pd.Series(d_values, index=data.index, dtype="float64")
    j_series = 3 * k_series - 2 * d_series
    return (
        [
            IndicatorSeries(id="k", label="K", type="line", scale="independent", points=_points(data, k_series)),
            IndicatorSeries(id="d", label="D", type="line", scale="independent", points=_points(data, d_series)),
            IndicatorSeries(id="j", label="J", type="line", scale="independent", points=_points(data, j_series)),
        ],
        [],
    )


ZHIXING_BULL_COLOR = "#f5c542"
ZHIXING_TREND_COLOR = "#eef4ff"
ZHIXING_BULL_WINDOWS = (("m1", 5), ("m2", 10), ("m3", 20), ("m4", 60))


def _calculate_zhixing_bull(
    data: pd.DataFrame,
    params: dict[str, Any],
) -> tuple[list[IndicatorSeries], list[str]]:
    """知行多空线：(MA(C,M1)+MA(C,M2)+MA(C,M3)+MA(C,M4))/4，默认 5/10/20/60。"""
    close = _required_numeric(data, "close")
    means = []
    for name, default in ZHIXING_BULL_WINDOWS:
        window = _positive_int(params.get(name, default), name)
        means.append(close.rolling(window=window).mean())
    values = sum(means) / len(means)
    return (
        [
            IndicatorSeries(
                id="zhixing-bull",
                label="多空线（黄线）",
                type="line",
                scale="price",
                points=_points(data, values),
                color=ZHIXING_BULL_COLOR,
            )
        ],
        [],
    )


def _calculate_zhixing_trend(
    data: pd.DataFrame,
    params: dict[str, Any],
) -> tuple[list[IndicatorSeries], list[str]]:
    """知行短期趋势线：EMA(EMA(C,10),10)，默认周期 10。"""
    period = _positive_int(params.get("period", 10), "period")
    close = _required_numeric(data, "close")
    first = close.ewm(span=period, adjust=False).mean()
    values = first.ewm(span=period, adjust=False).mean()
    return (
        [
            IndicatorSeries(
                id="zhixing-trend",
                label="趋势线（白线）",
                type="line",
                scale="price",
                points=_points(data, values),
                color=ZHIXING_TREND_COLOR,
            )
        ],
        [],
    )


def _calculate_boll(data: pd.DataFrame, params: dict[str, Any]) -> tuple[list[IndicatorSeries], list[str]]:
    window = _positive_int(params["window"], "window")
    std_multiplier = float(params["std"])
    close = _required_numeric(data, "close")
    mid = close.rolling(window=window).mean()
    std = close.rolling(window=window).std()
    upper = mid + std_multiplier * std
    lower = mid - std_multiplier * std
    return (
        [
            IndicatorSeries(id="upper", label="UPPER", type="line", scale="price", points=_points(data, upper)),
            IndicatorSeries(id="mid", label="MID", type="line", scale="price", points=_points(data, mid)),
            IndicatorSeries(id="lower", label="LOWER", type="line", scale="price", points=_points(data, lower)),
        ],
        [],
    )


def _required_numeric(data: pd.DataFrame, field: str) -> pd.Series:
    if field not in data.columns:
        msg = f"Required field is missing for indicator calculation: {field}"
        raise ValueError(msg)
    return pd.to_numeric(data[field], errors="coerce")


def _points(data: pd.DataFrame, values: pd.Series) -> list[dict[str, str | float | None]]:
    return [
        {"trade_date": str(trade_date), "value": _json_number(value)}
        for trade_date, value in zip(data["trade_date"], values, strict=True)
    ]


def _json_number(value: object) -> float | None:
    if pd.isna(value):
        return None
    return round(float(value), 6)


def _positive_int(value: object, name: str) -> int:
    if isinstance(value, bool):
        msg = f"{name} must be a positive integer"
        raise ValueError(msg)
    result = int(value)
    if result <= 0:
        msg = f"{name} must be a positive integer"
        raise ValueError(msg)
    return result


def _int_list(value: object, name: str) -> list[int]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        msg = f"{name} must be a list of positive integers"
        raise ValueError(msg)
    return [_positive_int(item, name) for item in value]
