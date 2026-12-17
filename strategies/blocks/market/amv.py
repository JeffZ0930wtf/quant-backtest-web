"""市场择时规则。每个回测实例持有自己的观察状态，只使用可见收盘序列。"""

import math
from dataclasses import dataclass

from strategies.blocks._settings import Controls
from strategies.blocks.market.opening_bias import opening_size


@dataclass(frozen=True)
class MarketDecision:
    is_open: bool
    entry: bool = False
    exit_reason: str | None = None
    size: float = 1.0
    restored: bool = False


class MarketTiming:
    """开闸与当日入场信号分开，size 只描述新仓比例。"""

    def __init__(self, params, *, ma_first=False):
        self.params = params
        self.ma_first = ma_first
        self.model = params["timing_model"]
        if self.model not in ("amv", "opening_bias", "always"):
            raise ValueError("不支持的市场择时方式")
        if params["amv_stop_mode"] not in ("confirm", "immediate"):
            raise ValueError("amv_stop_mode must be 'confirm' or 'immediate'")
        if not 0 < float(params["opening_size"]) <= 1 or not float(params["bias_limit"]) >= 0:
            raise ValueError("过热新仓比例须大于 0 且不超过 100%，偏离阈值不能为负")
        self.watch_day = None
        self.size = 1.0

    def update(self, amv, was_open):
        if self.model == "always":
            return MarketDecision(True, entry=True)
        if len(amv) < 2:
            return MarketDecision(was_open, size=self.size)
        current, previous = float(amv.iloc[-1]), float(amv.iloc[-2])
        if not math.isfinite(current) or not math.isfinite(previous) or previous <= 0:
            return MarketDecision(was_open, size=self.size)
        pct = (current / previous - 1.0) * 100.0
        prior = 0.0
        if len(amv) >= 3 and float(amv.iloc[-3]) > 0:
            prior = (previous / float(amv.iloc[-3]) - 1.0) * 100.0
        p = self.params
        window = int(p["ma_window"])
        ma = float(amv.iloc[-window:].mean()) if len(amv) >= window else None
        below = ma is not None and current < ma
        shock = pct <= float(p["amv_stop"])
        two_day = float(p["two_day_exit"])
        floor = float(p["two_day_floor"])
        confirming = self.watch_day == amv.index[-2]
        self.watch_day = None
        reason = None
        # B1 对同时发生的破均线和急跌优先记破均线。指数按急跌选择成交时点。
        if self.ma_first and below:
            reason = "ma_break"
        elif shock and (p["amv_stop_mode"] == "immediate" or ma is None or below):
            reason = "stop"
        elif two_day > 0 and floor > 0 and pct + prior <= -two_day and pct <= -floor:
            reason = "two_day"
        elif confirming and pct < 0:
            reason = "stop"
        elif below:
            reason = "ma_break"
        elif shock:
            self.watch_day = amv.index[-1]
        if reason is not None:
            self.size = 1.0
            if reason != "ma_break" or self.ma_first:
                reason = "amv_" + reason
            return MarketDecision(False, exit_reason=reason)

        strong = pct >= float(p["entry_threshold"])
        entry = strong or (pct + prior >= float(p["entry_threshold"]) and pct >= float(p["entry_floor"]))
        restored = False
        if self.model == "opening_bias":
            self.size, restored = opening_size(
                p, current=current, average=ma, strong=strong, entry=entry,
                was_open=was_open, previous_size=self.size,
            )
        return MarketDecision(was_open or entry, entry=entry, size=self.size, restored=restored)


TIMING_VISIBILITY = {
    **{field: {"timing_model": ["amv", "opening_bias"]} for field in (
        "entry_threshold", "entry_floor", "amv_stop", "amv_stop_mode", "ma_window", "two_day_exit", "two_day_floor"
    )},
    "bias_limit": {"timing_model": ["opening_bias"]},
    "opening_size": {"timing_model": ["opening_bias"]},
}
TIMING_DEFAULTS = {"timing_model": "amv", "bias_limit": 5.0, "opening_size": 0.5}
TIMING_UI = {
    "timing_model": {"label": "择时方式", "group": "市场择时", "type": "select", "options": [
        {"value": "amv", "label": "0AMV 开关闸"},
        {"value": "opening_bias", "label": "0AMV 首次开闸看偏离"},
        {"value": "always", "label": "不择时 · 始终允许入场"},
    ]},
    "bias_limit": {"label": "首次开闸偏离阈值", "group": "市场择时", "type": "percent", "min": 0,
                   "step": 0.1, "unit": "%", "description": "仅两日信号首次开闸时检查，偏离度以择时均线为基准。"},
    "opening_size": {"label": "过热时新仓比例", "group": "市场择时", "type": "ratio_percent", "scale": 100,
                     "min": 0.01, "max": 100, "step": 0.01, "unit": "%",
                     "description": "按正常开仓规模折算，后续单日强信号恢复。"},
}


def amv_controls(*, ma_first=False):
    """两份策略沿用原来的急跌处理方式、参数名与前端说明。"""
    defaults = {
        "timing_model": TIMING_DEFAULTS["timing_model"], "entry_threshold": 4.0, "entry_floor": 2.0, "ma_window": 10,
        "amv_stop_mode": "immediate" if ma_first else "confirm", "amv_stop": -2.3,
        "two_day_exit": 3.4, "two_day_floor": 1.5,
        "bias_limit": TIMING_DEFAULTS["bias_limit"], "opening_size": TIMING_DEFAULTS["opening_size"],
    }
    fields = {
        **TIMING_UI,
        "entry_threshold": {"label": "0AMV 入场阈值", "unit": "%", "group": "0AMV 入场", "type": "percent", "step": 0.1, "description": "单日涨幅门槛，或与前一日合计的两日门槛。"},
        "entry_floor": {"label": "两日入场当日下限", "unit": "%", "group": "0AMV 入场", "type": "percent", "step": 0.1, "description": "两日累计条件成立时，今日至少需要的涨幅。"},
        "ma_window": {"label": "0AMV 均线窗口", "unit": "交易日", "group": "退出规则", "type": "integer", "min": 1, "step": 1, "description": "0AMV 均线退出与数据预热窗口。"},
        "amv_stop": {"label": "0AMV 单日急跌阈值", "unit": "%", "group": "退出规则", "type": "percent", "step": 0.1, "description": "当日涨跌幅小于或等于此值时，按单日退出方式处理。"},
        "amv_stop_mode": {
            "label": "单日退出方式", "group": "退出规则", "type": "select",
            "options": [
                {"value": "confirm", "label": "均线上次日确认"},
                {"value": "immediate", "label": "当日立即退出"},
            ],
            "description": "确认模式下，急跌后仍在均线或以上，次日再跌才收盘退出。跌破均线的急跌、两日退出和峰值止损不等待。",
        },
        "two_day_exit": {"label": "0AMV 两日累计退出", "unit": "%", "group": "退出规则", "type": "percent", "step": 0.1, "description": "两日累计跌幅阈值；正数代表跌幅绝对值。0 关闭。"},
        "two_day_floor": {"label": "两日退出当日下限", "unit": "%", "group": "退出规则", "type": "percent", "step": 0.1, "description": "两日累计条件成立时，今日至少需要的跌幅绝对值。0 关闭。"},
    }
    if ma_first:
        fields.update({
            "amv_stop_mode": {"label": "单日急跌处理", "type": "select", "options": [
                {"value": "immediate", "label": "当天关闸"}, {"value": "confirm", "label": "均线上次日确认"}]},
            "entry_threshold": {"label": "0AMV 入场阈值", "unit": "%", "group": "0AMV 入场", "type": "percent", "step": 0.1, "description": "单日涨幅门槛，或与前一日合计的两日门槛。"},
            "entry_floor": {"label": "两日入场当日下限", "unit": "%", "group": "0AMV 入场", "type": "percent", "step": 0.1, "description": "两日累计条件成立时，今日至少需要的涨幅。"},
            "amv_stop": {"label": "0AMV 单日退出", "unit": "%", "group": "0AMV 退出", "type": "percent", "step": 0.1, "description": "触发后按单日急跌处理方式判断。"},
            "two_day_exit": {"label": "0AMV 两日累计退出", "unit": "%", "group": "0AMV 退出", "type": "percent", "step": 0.1, "description": "两日累计跌幅阈值；正数代表跌幅绝对值。0 关闭。"},
            "two_day_floor": {"label": "两日退出当日下限", "unit": "%", "group": "0AMV 退出", "type": "percent", "step": 0.1, "description": "两日累计条件成立时，今日至少需要的跌幅绝对值。0 关闭。"},
            "ma_window": {"label": "0AMV 均线窗口", "unit": "交易日", "group": "0AMV 退出", "type": "integer", "min": 1, "step": 1, "description": "gate 均线判定和预热所用窗口。"},
        })
    return Controls(defaults, fields, TIMING_VISIBILITY)
