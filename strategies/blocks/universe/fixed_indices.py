"""固定指数组合。零权重不订阅，正权重按合计值归一化。"""

import math
from typing import Any

from strategies.blocks._settings import Controls


_DEFAULT_SLEEVES = "idx2000:0.7,idx500:0.2,idx300:0.1"
INDEX_ASSETS = {
    "idx2000": "index:932000.CSI",
    "idx500": "index:000905.SH",
    "idx300": "index:000300.SH",
    "etf512100_qfq": "etf:512100.SH",
    "etf510300": "etf:510300.SH",
    "etf510500": "etf:510500.SH",
    "etf563300": "etf:563300.SH",
}

FIXED_INDICES = Controls(
    defaults={
        "sleeves": _DEFAULT_SLEEVES,
        "instrument_mode": "research",
    },
    fields={
        "instrument_mode": {"label": "交易标的", "type": "select", "options": [
            {"value": "research", "label": "研究模式 · 指数行情"},
            {"value": "etf", "label": "可交易模式 · 代表 ETF"}],
            "description": "指数可能包含发布前的回填行情。ETF 使用 563300、510500、510300 实际行情，仅上市后准入，未上市份额保留现金。"},
        "sleeves": {
            "label": "指数权重", "group": "组合配置", "type": "weights", "scale": 100,
            "options": [
                {"value": "idx2000", "label": "中证2000"},
                {"value": "idx500", "label": "中证500"},
                {"value": "idx300", "label": "沪深300"},
            ],
            "description": "分别设置三个指数的组合权重；可填 0，至少一个权重需大于 0。",
        },
    },
)


class FixedDirection:
    def __init__(self, sleeves, assets):
        self.assets = tuple(assets[code] for code, _ in sleeves)

    def on_date(self, day):
        return self.assets


def parse_sleeves(text: Any) -> tuple[tuple[str, float], ...]:
    raw = str(text or "").replace("，", ",").replace("；", ",").replace(";", ",")
    parsed: list[tuple[str, float]] = []
    seen: set[str] = set()
    for part in raw.split(","):
        item = part.strip()
        if not item:
            continue
        code, separator, value = item.partition(":")
        code = code.strip()
        if not separator or code not in INDEX_ASSETS or code in seen:
            raise ValueError(f"unsupported AMV sleeve: {item!r}")
        weight = float(value)
        if not math.isfinite(weight) or weight < 0:
            raise ValueError(f"AMV sleeve weight must be finite and nonnegative: {item!r}")
        seen.add(code)
        if weight > 0:
            parsed.append((code, weight))
    total = sum(weight for _, weight in parsed)
    if total <= 0:
        raise ValueError("sleeves must include at least one positive reference asset")
    return tuple((code, weight / total) for code, weight in parsed)


def sleeve_code(asset: str) -> str | None:
    return next((code for code, key in INDEX_ASSETS.items() if key == asset), None)


def tracking_expression(assets):
    benchmarks = {"563300.SH": "932000.CSI", "510500.SH": "000905.SH",
                  "510300.SH": "000300.SH", "512100.SH": "000852.SH"}
    return " | ".join(f"({asset} & tracking:{benchmarks[asset.split(':')[1]]})" for asset in assets)


def tradable_sleeves(sleeves, mode):
    if mode == "research":
        return sleeves
    if mode != "etf":
        raise ValueError("请选择指数研究或 ETF 模式")
    mapping = {"idx2000": "etf563300", "idx500": "etf510500", "idx300": "etf510300"}
    result = tuple((mapping.get(code, code), weight) for code, weight in sleeves)
    if len({k for k, _ in result}) != len(result):
        raise ValueError("同一 ETF 不可重复配置")
    return result
