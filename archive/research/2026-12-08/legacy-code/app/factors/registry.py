from __future__ import annotations

from typing import cast

from app.factors.models import FactorDefinition, FactorRequest, ResolvedFactorRequest


_DEFINITIONS: dict[str, FactorDefinition] = {
    "open": FactorDefinition(
        id="open",
        kind="market",
        name="开盘价",
        description="当日开盘价。",
        output_fields=["open"],
    ),
    "high": FactorDefinition(
        id="high",
        kind="market",
        name="最高价",
        description="当日最高价。",
        output_fields=["high"],
    ),
    "low": FactorDefinition(
        id="low",
        kind="market",
        name="最低价",
        description="当日最低价。",
        output_fields=["low"],
    ),
    "close": FactorDefinition(
        id="close",
        kind="market",
        name="收盘价",
        description="当日收盘价。",
        output_fields=["close"],
    ),
    "amount": FactorDefinition(
        id="amount",
        kind="market",
        name="成交额",
        description="当日成交额，单位元。",
        output_fields=["amount"],
    ),
    "volume": FactorDefinition(
        id="volume",
        kind="market",
        name="成交量",
        description="当日成交量，单位股。",
        output_fields=["volume"],
    ),
    "pct_chg": FactorDefinition(
        id="pct_chg",
        kind="market",
        name="涨跌幅",
        description="当日涨跌幅，小数收益率。",
        output_fields=["pct_chg"],
    ),
    "return_pct": FactorDefinition(
        id="return_pct",
        kind="window",
        name="窗口涨跌幅",
        description="close(trade_date) / close(N 个交易日前) - 1。",
        default_params={"window": 20},
        output_fields=["return_pct_20"],
        required_bars=21,
    ),
    "avg_amount": FactorDefinition(
        id="avg_amount",
        kind="window",
        name="近 N 日平均成交额",
        description="最近 N 个有行情交易日成交额均值，包含 trade_date。",
        default_params={"window": 20},
        output_fields=["avg_amount_20"],
        required_bars=20,
    ),
    "avg_volume": FactorDefinition(
        id="avg_volume",
        kind="window",
        name="近 N 日平均成交量",
        description="最近 N 个有行情交易日成交量均值，包含 trade_date。",
        default_params={"window": 20},
        output_fields=["avg_volume_20"],
        required_bars=20,
    ),
    "ma": FactorDefinition(
        id="ma",
        kind="indicator",
        name="均线",
        description="移动平均线指标。",
        default_params={"windows": [5, 10, 20]},
        output_fields=["ma5", "ma10", "ma20"],
        required_bars=20,
    ),
    "macd": FactorDefinition(
        id="macd",
        kind="indicator",
        name="MACD",
        description="MACD 指标。",
        default_params={"fast": 12, "slow": 26, "signal": 9},
        output_fields=["dif", "dea", "macd"],
        required_bars=60,
    ),
    "kdj": FactorDefinition(
        id="kdj",
        kind="indicator",
        name="KDJ",
        description="KDJ 指标。",
        default_params={"period": 9, "k": 3, "d": 3},
        output_fields=["k", "d", "j"],
        required_bars=9,
    ),
    "boll": FactorDefinition(
        id="boll",
        kind="indicator",
        name="BOLL",
        description="布林带指标。",
        default_params={"window": 20, "std": 2},
        output_fields=["upper", "mid", "lower"],
        required_bars=20,
    ),
    "total_mv": FactorDefinition(
        id="total_mv",
        kind="static",
        name="总市值",
        description="总市值，来自 daily basic，单位元。",
        output_fields=["total_mv"],
        status="stable",
    ),
    "circ_mv": FactorDefinition(
        id="circ_mv",
        kind="static",
        name="流通市值",
        description="流通市值，来自 daily basic，单位元。",
        output_fields=["circ_mv"],
        status="stable",
    ),
}


def get_factor_definition(factor_id: str) -> FactorDefinition:
    try:
        return _DEFINITIONS[factor_id]
    except KeyError as exc:
        msg = f"Unknown factor: {factor_id}"
        raise ValueError(msg) from exc


def list_factor_definitions() -> list[FactorDefinition]:
    """Return the current registry definitions in deterministic ID order."""
    return [_DEFINITIONS[key].model_copy(deep=True) for key in sorted(_DEFINITIONS)]


def resolve_factor_request(request: FactorRequest) -> ResolvedFactorRequest:
    definition = get_factor_definition(request.id)
    if definition.kind != request.kind:
        msg = f"Factor {request.id} kind mismatch: expected {definition.kind}, got {request.kind}"
        raise ValueError(msg)
    if definition.status == "unavailable":
        msg = f"Factor {definition.id} is defined but unavailable; daily basic data is not configured."
        raise ValueError(msg)

    params = {**definition.default_params, **request.params}
    output_fields = _output_fields(definition, request, params)
    return ResolvedFactorRequest(
        request=request,
        definition=definition,
        params=params,
        output_fields=output_fields,
    )


def _output_fields(
    definition: FactorDefinition,
    request: FactorRequest,
    params: dict[str, object],
) -> list[str]:
    if definition.id == "return_pct":
        default_fields = [f"return_pct_{params['window']}"]
    elif definition.id == "avg_amount":
        default_fields = [f"avg_amount_{params['window']}"]
    elif definition.id == "avg_volume":
        default_fields = [f"avg_volume_{params['window']}"]
    elif definition.id == "ma":
        windows = cast(list[int], params["windows"])
        default_fields = [f"ma{window}" for window in windows]
    else:
        default_fields = list(definition.output_fields)

    if not request.alias:
        return default_fields
    if len(default_fields) == 1:
        return [request.alias]
    return [f"{request.alias}_{field}" for field in default_fields]
