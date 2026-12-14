"""具名选股规则（preset）。

一个规则 = 「截面表达式过滤」+「可选的逐只股票二次条件」。

为什么不全写成表达式：像「过去一个月放量上涨、缩量下跌」这种条件要对一段时间内的
上涨日/下跌日分别求均值，表达式 DSL 没有条件聚合，必须在 Python 里按 pandas 算。

所有规则都是**纯函数**：给定 ``(as_of, 数据快照, 参数)`` 结果唯一，不读今天、不看未来。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

import pandas as pd

from app.screener.b1_rules import B1_DEFAULTS, compute_b1_rows

PostFilter = Callable[..., Optional[float]]


@dataclass(frozen=True)
class ScreenPreset:
    key: str
    name: str
    expression: str
    description: str
    conditions: Tuple[str, ...]
    post_filter: Optional[str] = None
    defaults: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "name": self.name,
            "expression": self.expression,
            "description": self.description,
            "conditions": list(self.conditions),
            "post_filter": self.post_filter,
            "defaults": dict(self.defaults),
        }


# 知行多空线：通达信里就是四条均线的算术平均
ZX_BULL = "(MA(close,5)+MA(close,10)+MA(close,20)+MA(close,60))/4"
ZX_TREND = "EMA(EMA(close,10),10)"

# KDJ 的 J 值：J = 3K - 2D，K = SMA(RSV,3,1)，RSV = (C-LLV(L,9))/(HHV(H,9)-LLV(L,9))*100
KDJ_J = (
    "3*SMA((close-LLV(low,9))/(HHV(high,9)-LLV(low,9))*100,3,1)"
    "-2*SMA(SMA((close-LLV(low,9))/(HHV(high,9)-LLV(low,9))*100,3,1),3,1)"
)

B1_EXPRESSION = (
    "volume <= MA(volume,5) "
    f"and {ZX_TREND} > {ZX_BULL} "
    f"and close > {ZX_BULL} "
    f"and {KDJ_J} < j_max"
)

B1_CONDITIONS = (
    "最新交易日成交量 ≤ 5 日平均成交量（缩量）",
    "白线在黄线上：EMA(EMA(C,10),10) > (MA5+MA10+MA20+MA60)/4",
    "当日收盘价在黄线上：close > (MA5+MA10+MA20+MA60)/4",
    "当日涨跌幅在 -2%～+2% 闭区间（含端点）",
    "过去 20 个交易日放量上涨、缩量下跌：上涨日均量 ≥ 下跌日均量的 1.5 倍",
    "KDJ 的 J 值 < 13（3K-2D 处于超卖区）",
)


def _pick_column(frame: pd.DataFrame, *names: str) -> Optional[str]:
    """行情表里列名可能是 volume 也可能是 vol，按顺序找第一个存在的。"""
    for name in names:
        if name in frame.columns:
            return name
    return None


def volume_trend_score(
    frame: pd.DataFrame,
    day: str,
    *,
    window: int = 20,
    ratio: float = 1.0,
    min_days: int = 3,
) -> Optional[float]:
    """过去 ``window`` 个交易日「放量上涨、缩量下跌」的强度。

    返回「上涨日均量 ÷ 下跌日均量」，不满足条件返回 ``None``：
    - 上涨日 / 下跌日任一类少于 ``min_days`` 天 → 样本不够，判不满足（保守）
    - 比值 < ``ratio`` → 不满足
    """
    dates = frame["trade_date"].astype(str).to_numpy()
    upto = dates <= str(day)
    data = frame.loc[upto].tail(int(window) + 1)
    if len(data) < int(min_days) * 2 + 1:
        return None
    close_key = _pick_column(data, "close")
    volume_key = _pick_column(data, "volume", "vol")
    if close_key is None or volume_key is None:
        return None
    close = pd.to_numeric(data[close_key], errors="coerce")
    volume = pd.to_numeric(data[volume_key], errors="coerce")
    change = close.pct_change()
    up = change > 0
    down = change < 0
    if int(up.sum()) < int(min_days) or int(down.sum()) < int(min_days):
        return None
    up_volume = float(volume[up].mean())
    down_volume = float(volume[down].mean())
    if not pd.notna(up_volume) or not pd.notna(down_volume) or down_volume <= 0:
        return None
    score = up_volume / down_volume
    if score < float(ratio):
        return None
    return round(score, 6)


def b1_rule_score(
    frame: pd.DataFrame,
    day: str,
    *,
    window: int = B1_DEFAULTS["window"],
    ratio: float = B1_DEFAULTS["ratio"],
    min_days: int = B1_DEFAULTS["min_days"],
    j_max: float = B1_DEFAULTS["j_max"],
    pct_min: float = B1_DEFAULTS["pct_min"],
    pct_max: float = B1_DEFAULTS["pct_max"],
) -> Optional[float]:
    """Apply the shared B1 rules to the requested day without reading ahead."""
    if frame is None or frame.empty:
        return None
    data = frame if "trade_date" in frame.columns else frame.reset_index()
    if "trade_date" not in data.columns:
        return None
    dates = data["trade_date"].astype(str).str.replace("-", "", regex=False)
    prefix = data.loc[dates <= str(day)]
    rows = compute_b1_rows(
        prefix,
        window=window,
        ratio=ratio,
        min_days=min_days,
        j_max=j_max,
        pct_min=pct_min,
        pct_max=pct_max,
    )
    matched = rows.loc[rows["trade_date"] == str(day), "score"]
    return float(matched.iloc[-1]) if not matched.empty else None


POST_FILTERS: Dict[str, PostFilter] = {
    "volume_trend": volume_trend_score,
    "b1_rules": b1_rule_score,
}

PRESETS: Dict[str, ScreenPreset] = {
    "b1": ScreenPreset(
        key="b1",
        name="B1选股",
        expression=B1_EXPRESSION,
        description="缩量站上知行多空线：当日涨跌幅在±2%内，且20日上涨日均量至少为下跌日均量的1.5倍",
        conditions=B1_CONDITIONS,
        post_filter="b1_rules",
        defaults=dict(B1_DEFAULTS),
    ),
}


def list_presets() -> List[Dict[str, Any]]:
    return [preset.to_dict() for preset in PRESETS.values()]


def get_preset(key: str) -> ScreenPreset:
    preset = PRESETS.get(str(key or "").strip().lower())
    if preset is None:
        available = "、".join(f"{item.key}（{item.name}）" for item in PRESETS.values())
        raise ValueError(f"不认识的选股规则 {key!r}（可用：{available}）")
    return preset
