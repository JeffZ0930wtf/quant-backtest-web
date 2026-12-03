from __future__ import annotations

from app.indicators.models import IndicatorDefinition, IndicatorOutput


_DEFINITIONS: dict[str, IndicatorDefinition] = {
    "ma": IndicatorDefinition(
        id="ma",
        name="均线",
        allowed_locations=["overlay"],
        default_location="overlay",
        default_params={"windows": [5, 10, 20]},
        outputs=[
            IndicatorOutput(id="ma5", label="MA5", type="line", scale="price"),
            IndicatorOutput(id="ma10", label="MA10", type="line", scale="price"),
            IndicatorOutput(id="ma20", label="MA20", type="line", scale="price"),
        ],
    ),
    "boll": IndicatorDefinition(
        id="boll",
        name="布林带",
        allowed_locations=["overlay"],
        default_location="overlay",
        default_params={"window": 20, "std": 2},
        outputs=[
            IndicatorOutput(id="upper", label="UPPER", type="line", scale="price"),
            IndicatorOutput(id="mid", label="MID", type="line", scale="price"),
            IndicatorOutput(id="lower", label="LOWER", type="line", scale="price"),
        ],
    ),
    "zhixing-bull": IndicatorDefinition(
        id="zhixing-bull",
        name="知行多空线",
        allowed_locations=["overlay"],
        default_location="overlay",
        default_params={"m1": 5, "m2": 10, "m3": 20, "m4": 60},
        outputs=[IndicatorOutput(id="zhixing-bull", label="多空线（黄线）", type="line", scale="price")],
    ),
    "zhixing-trend": IndicatorDefinition(
        id="zhixing-trend",
        name="知行短期趋势线",
        allowed_locations=["overlay"],
        default_location="overlay",
        default_params={"period": 10},
        outputs=[IndicatorOutput(id="zhixing-trend", label="趋势线（白线）", type="line", scale="price")],
    ),
    "volume": IndicatorDefinition(
        id="volume",
        name="成交量",
        allowed_locations=["pane"],
        default_location="pane",
        default_params={},
        outputs=[IndicatorOutput(id="volume", label="成交量", type="bar", scale="volume")],
    ),
    "amount": IndicatorDefinition(
        id="amount",
        name="成交额",
        allowed_locations=["pane"],
        default_location="pane",
        default_params={},
        outputs=[IndicatorOutput(id="amount", label="成交额", type="bar", scale="amount")],
    ),
    "macd": IndicatorDefinition(
        id="macd",
        name="MACD",
        allowed_locations=["pane"],
        default_location="pane",
        default_params={"fast": 12, "slow": 26, "signal": 9},
        outputs=[
            IndicatorOutput(id="dif", label="DIF", type="line", scale="independent"),
            IndicatorOutput(id="dea", label="DEA", type="line", scale="independent"),
            IndicatorOutput(id="macd", label="MACD", type="histogram", scale="independent"),
        ],
    ),
    "kdj": IndicatorDefinition(
        id="kdj",
        name="KDJ",
        allowed_locations=["pane"],
        default_location="pane",
        default_params={"period": 9, "k": 3, "d": 3},
        outputs=[
            IndicatorOutput(id="k", label="K", type="line", scale="independent"),
            IndicatorOutput(id="d", label="D", type="line", scale="independent"),
            IndicatorOutput(id="j", label="J", type="line", scale="independent"),
        ],
    ),
}


def list_indicator_definitions() -> list[IndicatorDefinition]:
    return list(_DEFINITIONS.values())


def get_indicator_definition(indicator_id: str) -> IndicatorDefinition:
    try:
        return _DEFINITIONS[indicator_id]
    except KeyError:
        msg = f"Unknown indicator: {indicator_id}"
        raise ValueError(msg) from None
