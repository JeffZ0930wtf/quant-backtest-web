"""B1 闸门 v5 决策策略。

数据与候选：requirements() 声明仓库量价日线、AMV 和 B1 名单。按需
声明 ST 与 circ_mv 特征，价格遵从请求的复权范围。候选函数只读当前 B1 名单，按
score 降序、code 升序排序，并要求当日有效正收盘和正成交量、当日涨跌幅在 [-2%, +2%]；
B1技术名单由共享规则计算：20日上涨日均量至少为下跌日均量的1.5倍，并保留原有量、
双EMA、黄线与J条件。还可按参数排除 ST，并按 circ_mv_yi（亿元）筛选。它不下单、
不抽样、不改状态。
white readd 复用同一份完整当日入场候选，不绕过上述过滤。

入场：AMV 当日变化 >= entry_threshold，或两日变化合计达到 entry_threshold 且
今日变化 >= entry_floor 时打开 gate。AMV 均线跌破、单日下跌和两日下跌依次检查，
均线跌破优先，其次 amv_stop，再次 two_day_exit/two_day_floor。退出信号优先于同日
入场，关闭 gate 并撤销待入场意图。gate 打开时用 max_positions 扣除持仓与待入场槽位，再以
Random(f"{seed}:{trade_date}") 对筛选候选抽样；每个新槽按 1/max_positions 目标权重
在 same_close 买入，订单 TIF 为 DAY。

AMV 退出与减仓：amv_liquidate=False 时 gate 仍关闭，但不因 AMV 信号清仓；full
模式对所有持仓提交 AMV 全退出。trim 模式下，今日 AMV 跌幅达到 amv_stop 仍全退；
否则当前 AMV 低于 amv_trim_ma 日均线时减持一半并在 next_close 执行。全退出的
amv_exit_timing="open" / "close" 分别对应 next_open / next_close。兼容开关
当 amv_liquidate=True 时，amv_crash_same_day=True 会把任何 AMV 退出（包括均线退出）
都改为 same_close 全退出，而不只处理急跌。独立的 amv_fast_ma 快线规则在 AMV 低于该均线时对每个持仓减半，
same_close、DAY；每轮仅触发一次，AMV 回到均线上方或组合空仓后重置。AMV 全退出
优先于个股减仓，并会请求取消同标的待处理部分卖单。

个股退出以最近已完成收盘价和实际 entry_price 为基准。普通 stop_loss 要连续两次
收盘收益 <= -stop_loss 才确认；第一次仅记录待确认，收复后清除。随后检查可选的
放量下跌：big_drop 必须为负值，且成交量 >= big_vol_mult * 五日均量。之后识别影线
模式：量 >= shadow_vol_mult * 二十日均量、最高价接近 shadow_high_ratio * 60 日高、
振幅及上下影线达到相对前收盘的百分比门槛、实体/振幅不超过 shadow_body_ratio；
收阳为 bull，其他为 bear。bear 首次触发按 shadow_bear_trim 比例减仓；bull 连续
两日收盘低于 MA5 时减去 projected 持仓的三分之一。white 是 10 周期双重 EMA，连续
两日收盘在 white 下方时，white_trim 按原 slot_quantity 的三分之一减仓。yellow 是
(MA5+MA10+MA20+MA60)/4，连续两日收盘低于 yellow 时全退。最后，若持仓未曾达到
min_gain、期限退出已启用、持有交易日数达到 hold_days 且当前收益仍低于 min_gain，则全退。个股
确认卖出和所有分段减仓均为 same_close、DAY；全退覆盖同日分段单。

white_trim 卖出成交且仍有持仓后才设置 rearm；启用 readd_on_signal 时，后续交易日
只有 gate 开启、该资产仍通过完整当日候选过滤、无待卖单且仍有差额时，才按原
slot_quantity 补足，在 same_close 买入、DAY。任何实际卖出成交日期都会阻止同一资产
当日补仓或重新入场；重加成交达到原槽位后解除 rearm。部分成交只按 fill 更新持仓；
阶段推进、白线计数重置和重加资格在关联卖出成交后更新，拒绝/取消/过期不会当作已完成减仓。
比例和槽位目标由 ctx.normalize_quantity 按本次 lot 环境取整；shadow/white 比例低于
最小手时按策略意图可归一为全清，AMV 半减则明确不允许因取整而全清。

参数及单位：max_positions 是槽位数；hold_days 是 AMV 日期序列中的交易日数，999 仍表示
999 个交易日；hold_days_enabled=False 可明确关闭期限退出。min_gain 是期限内最低涨幅门槛；
stop_loss、big_drop、entry_threshold、entry_floor、amv_stop、two_day_exit、
two_day_floor、shadow_range_min、shadow_shadow_min 均以百分数值表示（3 表示 3%）。
big_drop 默认 0 表示关闭。mv_min/mv_max 使用亿元；0/1e9 表示不设有效市值边界。
big_vol_mult、shadow_vol_mult 是成交量倍数；shadow_bear_trim 是 0..1 持仓比例；
shadow_body_ratio 是实体占振幅比例；shadow_high_ratio 是最高价/60 日高比例。
exclude_st、white_trim、readd_on_signal、shadow_exit、amv_liquidate 是开关；seed 是
按交易日重现抽样的整数；ma_window、amv_fast_ma、amv_trim_ma 是 AMV 均线窗口日数，
amv_fast_ma=0 关闭快减；amv_exit_mode 为 full 或 trim；amv_exit_timing 为 open 或
close；amv_crash_same_day 为广义 AMV 同日全退开关。

反馈与 helpers：订单终态释放对应 pending entry/sale/readd；实际 fill 才创建或更新
持仓规则、槽位数量、卖出阶段和 rearm。纯 helper 只计算指标、gate、影线形态、交易日
数或调用 ctx.normalize_quantity 归一化目标数量；它不提交撮合、不管理账户。费用、
资金、整手及成交规则来自本次回测环境；每笔策略订单显式声明 timing 与 DAY。
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from app.backtest.data import BarRequest, DataRequirements
from app.backtest.indicators import EWMMean, PctChange, RollingMax, RollingMean
from app.backtest.orders import BookSpec
from app.backtest.strategy import DecisionStrategy
from app.market.scope import AssetRef, AssetType
from app.screener.b1_rules import pct_in_closed_interval


KEY = "b1-gate-v5"
LABEL = 'B1'
_DEFAULTS: dict[str, Any] = {
    "max_positions": 3,
    "hold_days_enabled": True,
    "hold_days": 999,
    "min_gain": 3.0,
    "stop_loss": 10.0,
    "exclude_st": True,
    "big_vol_mult": 2.0,
    "big_drop": 0.0,
    "white_trim": True,
    "readd_on_signal": True,
    "shadow_exit": True,
    "shadow_bear_trim": 0.6667,
    "shadow_vol_mult": 2.0,
    "shadow_range_min": 6.0,
    "shadow_shadow_min": 2.0,
    "shadow_body_ratio": 0.45,
    "shadow_high_ratio": 0.97,
    "entry_threshold": 4.0,
    "entry_floor": 2.0,
    "amv_stop": -2.3,
    "two_day_exit": 3.4,
    "two_day_floor": 1.5,
    "mv_min": 0.0,
    "mv_max": 1e9,
    "ma_window": 10,
    "seed": 42,
    "amv_liquidate": True,
    "amv_fast_ma": 0,
    "amv_exit_mode": "full",
    "amv_trim_ma": 10,
    # Close is the historical default: D close decision fills at D+1 close.
    "amv_exit_timing": "close",
    # Preserves the broad legacy `flag and exits[i]` override for every AMV exit.
    "amv_crash_same_day": False,
}
_RETIRED = {
    "initial_cash": "initial capital is an engine run setting",
    "amv_path": "AMV is declared through portable DataRequirements",
    "calendar_path": "AMV calendar is declared through portable DataRequirements",
}
_BOOK = "main"


@dataclass
class _PositionRules:
    entry_date: str
    slot_quantity: float
    reached: bool = False
    stop_pending: bool = False
    below_yellow: int = 0
    below_white: int = 0
    below_ma5: int = 0
    shadow_mode: str | None = None
    shadow_stage: int = 0
    rearm: bool = False


class _PositionIndicatorState:
    """Incremental numeric indicators for one currently held asset."""

    def __init__(self) -> None:
        self.last_date: str | None = None
        self.previous_row: dict[str, Any] | None = None
        self.latest_row: dict[str, Any] | None = None
        self.close_ma5 = RollingMean(5, min_periods=5)
        self.close_ma10 = RollingMean(10, min_periods=10)
        self.close_ma20 = RollingMean(20, min_periods=20)
        self.close_ma60 = RollingMean(60, min_periods=60)
        self.close_ewm_first = EWMMean(span=10)
        self.close_ewm_second = EWMMean(span=10)
        self.volume_ma5 = RollingMean(5, min_periods=5)
        self.volume_ma20 = RollingMean(20, min_periods=20)
        self.high_max60 = RollingMax(60, min_periods=60)
        self.close_pct = PctChange()

    def advance(self, history: pd.DataFrame) -> None:
        if history is None or history.empty:
            return
        columns = ("open", "high", "low", "close", "volume")
        values: dict[str, np.ndarray] = {}
        for name in columns:
            if name in history.columns:
                values[name] = pd.to_numeric(history[name], errors="coerce").to_numpy(dtype=float, na_value=np.nan)
            else:
                values[name] = np.full(len(history), np.nan, dtype=float)
        dates = history["trade_date"].astype(str).to_numpy()
        rows = zip(
            dates,
            values["open"],
            values["high"],
            values["low"],
            values["close"],
            values["volume"],
        )
        for trade_date, open_value, high_value, low_value, close, volume in rows:
            trade_date = str(trade_date)
            if not trade_date or (self.last_date is not None and trade_date <= self.last_date):
                continue
            high = high_value
            ma5 = self.close_ma5.update(close)
            ma10 = self.close_ma10.update(close)
            ma20 = self.close_ma20.update(close)
            ma60 = self.close_ma60.update(close)
            ewm_first = self.close_ewm_first.update(close)
            white = self.close_ewm_second.update(ewm_first)
            volume_ma5 = self.volume_ma5.update(volume)
            volume_ma20 = self.volume_ma20.update(volume)
            high60 = self.high_max60.update(high)
            pct = self.close_pct.update(close) * 100.0
            row = {
                "trade_date": trade_date,
                "open": _number(open_value),
                "high": _number(high),
                "low": _number(low_value),
                "close": _number(close),
                "volume": _number(volume),
                "ma5": ma5,
                "yellow": (ma5 + ma10 + ma20 + ma60) / 4.0,
                "white": white,
                "volume_ma5": volume_ma5,
                "volume_ma20": volume_ma20,
                "high60": high60,
                "pct": pct,
            }
            self.previous_row = self.latest_row
            self.latest_row = row
            self.last_date = trade_date


class B1GateV5DecisionStrategy(DecisionStrategy):
    key = KEY
    label = LABEL
    description = "B1 候选池配合 0AMV 入场、分层个股风控与仓位管理。"
    default_params = _DEFAULTS
    ui = {
        "parameters": {
            "max_positions": {"label": "最大持仓数", "unit": "只", "group": "仓位", "type": "integer", "min": 1, "step": 1, "description": "同时持有的最大股票数量。"},
            "hold_days_enabled": {"label": "启用期限退出", "group": "个股退出", "type": "boolean", "description": "未达到最低涨幅时，达到持有期限后退出。"},
            "hold_days": {"label": "持有期限", "unit": "交易日", "group": "个股退出", "type": "integer", "min": 0, "step": 1, "description": "从买入日之后计算；999 保留为 999 个交易日。"},
            "min_gain": {"label": "期限内最低涨幅", "unit": "%", "group": "个股退出", "type": "percent", "step": 0.1, "description": "持仓期间至少达到的涨幅；期限到达时仍低于此值才退出。"},
            "stop_loss": {"label": "连续收盘止损", "unit": "%", "group": "个股退出", "type": "percent", "step": 0.1, "description": "连续两次收盘收益不高于该亏损门槛时退出。0 表示不触发。"},
            "exclude_st": {"label": "排除 ST", "group": "候选过滤", "type": "boolean", "description": "候选股票为 ST 时跳过。"},
            "mv_min": {"label": "流通市值下限", "unit": "亿元", "group": "候选过滤", "type": "money_yi", "min": 0, "step": 1, "description": "0 表示不设下限。"},
            "mv_max": {"label": "流通市值上限", "unit": "亿元", "group": "候选过滤", "type": "money_yi", "min": 0, "step": 1, "blank_value": 1000000000.0, "description": "留空表示无上限。"},
            "big_drop": {"label": "放量长阴跌幅", "unit": "%", "group": "个股退出", "type": "percent", "step": 0.1, "description": "配合放量条件触发退出；0 关闭该规则。"},
            "big_vol_mult": {"label": "长阴放量倍数", "unit": "倍", "group": "个股退出", "type": "number", "min": 0, "step": 0.1, "description": "当日成交量相对五日均量的倍数。"},
            "white_trim": {"label": "白线减仓", "group": "个股退出", "type": "boolean", "description": "连续两日收盘价低于白线时减仓。"},
            "readd_on_signal": {"label": "白线减仓后补回", "group": "个股退出", "type": "boolean", "description": "减仓成交后，信号恢复时补足原槽位。"},
            "shadow_exit": {"label": "启用影线规则", "group": "影线退出", "type": "boolean", "description": "按放量、影线和实体比例识别影线退出形态。"},
            "shadow_bear_trim": {"label": "阴线首次减仓", "unit": "% 持仓", "group": "影线退出", "type": "ratio_percent", "scale": 100, "min": 0, "max": 100, "step": 0.01, "description": "首次识别 bear 形态时减持的当前持仓比例。"},
            "shadow_vol_mult": {"label": "影线放量倍数", "unit": "倍", "group": "影线退出", "type": "number", "min": 0, "step": 0.1, "description": "当日成交量相对二十日均量的倍数。"},
            "shadow_range_min": {"label": "影线最小振幅", "unit": "%", "group": "影线退出", "type": "percent", "step": 0.1, "description": "影线形态要求的最低日内振幅。"},
            "shadow_shadow_min": {"label": "影线最小长度", "unit": "%", "group": "影线退出", "type": "percent", "step": 0.1, "description": "上影或下影相对前收盘价的最低长度。"},
            "shadow_body_ratio": {"label": "实体占振幅上限", "unit": "%", "group": "影线退出", "type": "ratio_percent", "scale": 100, "min": 0, "max": 100, "step": 0.1, "description": "K 线实体占当日振幅的最大比例。"},
            "shadow_high_ratio": {"label": "接近 60 日高点", "unit": "%", "group": "影线退出", "type": "ratio_percent", "scale": 100, "min": 0, "max": 100, "step": 0.1, "description": "最高价相对 60 日高点的最低比例。"},
            "entry_threshold": {"label": "0AMV 入场阈值", "unit": "%", "group": "0AMV 入场", "type": "percent", "step": 0.1, "description": "单日涨幅门槛，或与前一日合计的两日门槛。"},
            "entry_floor": {"label": "两日入场当日下限", "unit": "%", "group": "0AMV 入场", "type": "percent", "step": 0.1, "description": "两日累计条件成立时，今日至少需要的涨幅。"},
            "amv_stop": {"label": "0AMV 单日退出", "unit": "%", "group": "0AMV 退出", "type": "percent", "step": 0.1, "description": "单日跌幅达到此值时关闭 gate。"},
            "two_day_exit": {"label": "0AMV 两日累计退出", "unit": "%", "group": "0AMV 退出", "type": "percent", "step": 0.1, "description": "两日累计跌幅阈值；正数代表跌幅绝对值。0 关闭。"},
            "two_day_floor": {"label": "两日退出当日下限", "unit": "%", "group": "0AMV 退出", "type": "percent", "step": 0.1, "description": "两日累计条件成立时，今日至少需要的跌幅绝对值。0 关闭。"},
            "ma_window": {"label": "0AMV 均线窗口", "unit": "交易日", "group": "0AMV 退出", "type": "integer", "min": 1, "step": 1, "description": "gate 均线判定和预热所用窗口。"},
            "seed": {"label": "候选抽样种子", "group": "仓位", "type": "integer", "step": 1, "description": "相同交易日和参数产生可复现的候选抽样。"},
            "amv_liquidate": {"label": "0AMV 信号全退", "group": "0AMV 退出", "type": "boolean", "description": "信号关闭 gate 时是否清仓。"},
            "amv_fast_ma": {"label": "0AMV 快线减半", "unit": "交易日", "group": "0AMV 减仓", "type": "integer", "min": 0, "step": 1, "description": "低于该窗口均线时减半；0 关闭。"},
            "amv_exit_mode": {"label": "0AMV 退出方式", "group": "0AMV 退出", "type": "select", "options": [{"value": "full", "label": "全部退出"}, {"value": "trim", "label": "按均线减仓"}], "description": "选择 0AMV 退出信号触发后的持仓处理方式。"},
            "amv_trim_ma": {"label": "0AMV 减仓均线", "unit": "交易日", "group": "0AMV 减仓", "type": "integer", "min": 1, "step": 1, "description": "trim 模式的持仓减仓均线窗口。"},
            "amv_exit_timing": {"label": "0AMV 全退时点", "group": "0AMV 退出", "type": "select", "options": [{"value": "open", "label": "下一交易日开盘"}, {"value": "close", "label": "下一交易日收盘"}], "description": "全退订单使用的执行时点。"},
            "amv_crash_same_day": {"label": "AMV 退出同日成交", "group": "0AMV 退出", "type": "boolean", "description": "启用后，所有 AMV 退出（包括均线退出）改为同日收盘全退。"},
        },
    }

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        supplied = dict(params or {})
        retired = sorted(set(supplied) & _RETIRED.keys())
        if retired:
            key = retired[0]
            raise ValueError(f"{key} is retired: {_RETIRED[key]}")
        unknown = sorted(set(supplied) - self.default_params.keys())
        if unknown:
            raise ValueError(f"unsupported B1 v5 parameters: {', '.join(unknown)}")
        super().__init__(supplied)
        if self.params["amv_exit_timing"] not in {"open", "close"}:
            raise ValueError("amv_exit_timing must be 'open' or 'close'")
        if not isinstance(self.params["amv_crash_same_day"], bool):
            raise ValueError("amv_crash_same_day must be a boolean; true affects every AMV exit signal")
        if self.param_int("max_positions", 3) <= 0:
            raise ValueError("max_positions must be positive")
        if self.param_int("hold_days", 999) < 0:
            raise ValueError("hold_days must be nonnegative")
        if self.param_int("ma_window", 10) <= 0:
            raise ValueError("ma_window must be positive")
        if self.param("amv_exit_mode", "full") not in {"full", "trim"}:
            raise ValueError("amv_exit_mode must be 'full' or 'trim'")
        if not 0.0 <= self.param_float("shadow_bear_trim", 0.6667) <= 1.0:
            raise ValueError("shadow_bear_trim must be between 0 and 1")

        self._positions: dict[str, _PositionRules] = {}
        self._pending_entries: dict[str, str] = {}
        self._pending_sales: dict[str, dict[str, Any]] = {}
        self._pending_readds: dict[str, str] = {}
        self._last_sell_dates: dict[str, str] = {}
        self._terminal_orders: set[str] = set()
        self._position_indicators: dict[str, _PositionIndicatorState] = {}
        self._gate_open = False
        self._fast_trimmed = False

    def requirements(self) -> DataRequirements:
        features = []
        if self.params["exclude_st"]:
            features.append("st_status")
        if self.params["mv_min"] > 0 or self.params["mv_max"] < 1e9:
            features.append("circ_mv")
        return DataRequirements(
            universe="all_a",
            price_source="warehouse",
            bars=BarRequest(("open", "high", "low", "close", "volume"), max(120, self.param_int("ma_window", 10))),
            warmup_bars=max(120, self.param_int("ma_window", 10)),
            series=("amv",),
            features=tuple(features),
            selection="b1",
        )

    def books(self) -> tuple[BookSpec, ...]:
        return (BookSpec("main", 1.0),)

    def select_candidates(self, ctx: Any) -> list[dict[str, Any]]:
        """Return eligible B1 candidates in the original stable score order."""
        selection = ctx.selection("b1")
        ranked = sorted(
            ((str(row["code"]), float(row.get("score", 0.0))) for row in selection if row.get("code")),
            key=lambda item: (-item[1], item[0]),
        )
        candidates: list[dict[str, Any]] = []
        keys = [AssetRef(asset_type=AssetType.STOCK, code=code).key for code, _ in ranked]
        histories = ctx.histories(keys, bars=2)
        for key, (code, score) in zip(keys, ranked):
            frame = histories[key]
            if frame.empty or str(frame.iloc[-1]["trade_date"]) != ctx.trade_date:
                continue
            close_values = pd.to_numeric(frame["close"], errors="coerce") if "close" in frame else pd.Series(dtype=float)
            volume_values = pd.to_numeric(frame["volume"], errors="coerce") if "volume" in frame else pd.Series(dtype=float)
            price = _number(close_values.iloc[-1]) if len(close_values) else None
            volume = _number(volume_values.iloc[-1]) if len(volume_values) else None
            if price is None or price <= 0 or volume is None or volume <= 0:
                continue
            pct = _candidate_pct(ctx, key, price, close_values)
            if not pct_in_closed_interval(pct, lower=-2.0, upper=2.0):
                continue
            if pct is not None and pct >= 9.8:
                continue
            if self.params["exclude_st"]:
                status = ctx.feature("st_status", key)
                if status and bool(status.get("is_st")):
                    continue
            if self.params["mv_min"] > 0 or self.params["mv_max"] < 1e9:
                market_value = ctx.feature("circ_mv", key)
                if market_value is None or str(market_value.get("trade_date")) != ctx.trade_date:
                    continue
                value = _number(market_value.get("circ_mv_yi"))
                if value is None or value < self.param_float("mv_min", 0.0) or value > self.param_float("mv_max", 1e9):
                    continue
            candidates.append({"asset": key, "code": code, "score": score})
        return candidates

    def on_order(self, ctx: Any, order: Any) -> None:
        order_id = order.order_id
        if order.status == "filled":
            self._terminal_orders.add(order_id)
            return
        if order.status in {"canceled", "rejected", "expired"}:
            self._pending_entries.pop(order_id, None)
            self._pending_sales.pop(order_id, None)
            self._pending_readds.pop(order_id, None)
            self._terminal_orders.discard(order_id)

    def on_fill(self, ctx: Any, fill: Any) -> None:
        order_id = getattr(fill, "order_id", None)
        rules = self._positions.get(fill.asset)
        if fill.side == "buy":
            if fill.reason == "b1_readd":
                if rules is not None and fill.position_after >= rules.slot_quantity - 1e-9:
                    rules.rearm = False
            elif rules is None:
                self._positions[fill.asset] = _PositionRules(fill.trade_date, fill.quantity)
            else:
                rules.slot_quantity += fill.quantity
        else:
            action = self._pending_sales.get(order_id)
            if action is not None and not action["applied"]:
                self._apply_sale_transitions(fill, action["transitions"])
                action["applied"] = True
            self._last_sell_dates[fill.asset] = str(fill.trade_date)
            if fill.position_after <= 1e-9:
                self._positions.pop(fill.asset, None)
                self._position_indicators.pop(fill.asset, None)

        if order_id in self._terminal_orders:
            self._terminal_orders.discard(order_id)
            self._pending_entries.pop(order_id, None)
            self._pending_sales.pop(order_id, None)
            self._pending_readds.pop(order_id, None)

    def _apply_sale_transitions(self, fill: Any, transitions: dict[str, bool]) -> None:
        rules = self._positions.get(fill.asset)
        if rules is not None:
            if transitions.get("shadow_stage_1"):
                rules.shadow_stage = max(rules.shadow_stage, 1)
            if transitions.get("shadow_stage_2"):
                rules.shadow_stage = max(rules.shadow_stage, 2)
            if transitions.get("white_trim"):
                rules.below_white = 0
                rules.rearm = True
        if transitions.get("amv_fast"):
            self._fast_trimmed = True

    def on_bar(self, ctx: Any) -> None:
        self._last_sell_dates = {
            asset: sell_date
            for asset, sell_date in self._last_sell_dates.items()
            if sell_date >= ctx.trade_date
        }
        amv = ctx.series("amv")
        entry_signal, amv_exit = _gate_signal(amv, self.params)
        if amv_exit is not None:
            self._gate_open = False
        elif entry_signal:
            self._gate_open = True

        if not self._gate_open:
            for order_id in tuple(self._pending_entries):
                ctx.cancel_order(order_id)
            for order_id in tuple(self._pending_readds):
                ctx.cancel_order(order_id)

        positions = {position.asset: position for position in ctx.positions(_BOOK)}
        if not positions:
            self._fast_trimmed = False

        full_exits: dict[str, str] = {}
        full_exit_timing: dict[str, str] = {}
        full_exit_transitions: dict[str, dict[str, bool]] = {}
        partial_sales: dict[str, list[dict[str, Any]]] = {}

        current_amv = float(amv.iloc[-1]) if len(amv) else float("nan")
        fast_ma = self.param_int("amv_fast_ma", 0)
        if positions and fast_ma > 0 and len(amv) >= fast_ma:
            fast_level = float(amv.iloc[-fast_ma:].mean())
            if current_amv >= fast_level:
                self._fast_trimmed = False
            elif not self._fast_trimmed and not self._has_pending_sale_reason("amv_fast"):
                for key, position in positions.items():
                    quantity = _amv_half_trim(ctx, position.quantity)
                    if quantity:
                        partial_sales.setdefault(key, []).append(
                            {
                                "quantity": quantity,
                                "reason": "amv_fast",
                                "timing": "same_close",
                                "transitions": {"amv_fast": True},
                            }
                        )

        if amv_exit is not None and self.params["amv_liquidate"]:
            if self.params["amv_crash_same_day"]:
                # Compatibility with the archived `flag and exits[i]` predicate:
                # every AMV exit reason, including MA break, is same-close.
                for key in positions:
                    full_exits[key] = amv_exit
            elif self.params["amv_exit_mode"] == "full":
                for key in positions:
                    full_exits[key] = amv_exit
            else:
                current_pct = _pct_change(amv)
                if current_pct <= self.param_float("amv_stop", -2.3):
                    for key in positions:
                        full_exits[key] = "amv_stop"
                elif _below_average(amv, self.param_int("amv_trim_ma", 10)):
                    for key, position in positions.items():
                        scheduled = sum(
                            item["quantity"] for item in partial_sales.get(key, [])
                        )
                        remaining = max(0.0, position.quantity - scheduled)
                        quantity = _amv_half_trim(ctx, remaining) if remaining else 0.0
                        if quantity:
                            partial_sales.setdefault(key, []).append(
                                {
                                    "quantity": quantity,
                                    "reason": "amv_trim",
                                    "timing": "same_close" if self.params["amv_crash_same_day"] else "next_close",
                                    "transitions": {},
                                }
                            )

        for key, position in positions.items():
            if key in full_exits:
                continue
            asset = AssetRef.parse(key)
            indicator_state, row = self._position_indicator_row(ctx, asset)
            if row is None:
                continue
            rules = self._positions.get(key)
            if rules is None:
                rules = _PositionRules(position.entry_date, position.quantity)
                self._positions[key] = rules
            price = _number(row.get("close"))
            if price is None or price <= 0:
                continue
            current_quantity = position.quantity
            sells = partial_sales.setdefault(key, [])
            projected_quantity = max(0.0, current_quantity - sum(item["quantity"] for item in sells))
            entry_price = position.entry_price
            cumulative = (price / entry_price - 1.0) * 100.0 if entry_price > 0 else 0.0
            if not rules.reached and cumulative >= self.param_float("min_gain", 3.0):
                rules.reached = True

            why: str | None = None
            stop_loss = self.param_float("stop_loss", 10.0)
            if stop_loss > 0 and cumulative <= -abs(stop_loss):
                if rules.stop_pending:
                    why = "stop_loss"
                else:
                    rules.stop_pending = True
            elif rules.stop_pending:
                rules.stop_pending = False

            volume = _number(row.get("volume"))
            volume_ma5 = _number(row.get("volume_ma5"))
            daily_pct = _number(row.get("pct"))
            if (
                why is None
                and self.param_float("big_drop", 0.0) < 0
                and volume is not None
                and volume_ma5 is not None
                and volume_ma5 > 0
                and volume >= self.param_float("big_vol_mult", 2.0) * volume_ma5
                and daily_pct is not None
                and daily_pct <= self.param_float("big_drop", 0.0)
            ):
                why = "big_drop"

            if why is None and self.params["shadow_exit"] and rules.shadow_mode is None:
                mode = _shadow_mode(row, indicator_state.previous_row, self.params)
                if mode is not None:
                    rules.shadow_mode = mode
            if why is None and rules.shadow_mode == "bear" and rules.shadow_stage == 0:
                quantity = _fractional_lot(
                    ctx, projected_quantity, self.param_float("shadow_bear_trim", 0.6667)
                )
                if quantity:
                    sells.append(
                        {
                            "quantity": quantity,
                            "reason": "shadow_bear",
                            "timing": "same_close",
                            "transitions": {"shadow_stage_2": True},
                        }
                    )
                    projected_quantity = max(0.0, projected_quantity - quantity)

            ma5 = _number(row.get("ma5"))
            white = _number(row.get("white"))
            yellow = _number(row.get("yellow"))
            rules.below_ma5 = rules.below_ma5 + 1 if ma5 is not None and price < ma5 else 0
            rules.below_white = rules.below_white + 1 if white is not None and price < white else 0
            rules.below_yellow = rules.below_yellow + 1 if yellow is not None and price < yellow else 0

            if why is None and rules.shadow_mode == "bull" and rules.shadow_stage == 0 and rules.below_ma5 >= 2:
                quantity = _fractional_lot(ctx, projected_quantity, 1.0 / 3.0)
                if quantity:
                    sells.append(
                        {
                            "quantity": quantity,
                            "reason": "shadow_bull_ma5",
                            "timing": "same_close",
                            "transitions": {"shadow_stage_1": True},
                        }
                    )
                    projected_quantity = max(0.0, projected_quantity - quantity)

            if why is None and self.params["white_trim"] and rules.below_white >= 2 and projected_quantity > 0:
                quantity = _slot_trim_quantity(ctx, rules.slot_quantity, projected_quantity)
                if quantity:
                    sells.append(
                        {
                            "quantity": quantity,
                            "reason": "white_trim",
                            "timing": "same_close",
                            "transitions": {"white_trim": True},
                        }
                    )
                    projected_quantity = max(0.0, projected_quantity - quantity)

            if why is None and rules.below_yellow >= 2:
                why = "ma_break"
            if (
                why is None
                and self.params["hold_days_enabled"]
                and not rules.reached
                and _held_days(ctx, rules.entry_date) >= self.param_int("hold_days", 999)
                and cumulative < self.param_float("min_gain", 3.0)
            ):
                why = "hold_3d"

            if why is not None:
                full_exits[key] = why

        for key, sells in partial_sales.items():
            position = positions.get(key)
            if position is None or key in full_exits:
                continue
            groups: dict[str, list[dict[str, Any]]] = {}
            for item in sells:
                if item["quantity"] > 0:
                    groups.setdefault(item["timing"], []).append(item)
            for timing, group in groups.items():
                if sum(item["quantity"] for item in group) >= position.quantity - 1e-9:
                    full_exits[key] = "+".join(dict.fromkeys(item["reason"] for item in group))
                    full_exit_timing[key] = timing
                    full_exit_transitions[key] = _merge_transitions(group)
                    break

        for key, reason in full_exits.items():
            timing = full_exit_timing.get(key, self._full_exit_timing(reason, amv_exit))
            self._cancel_pending_partial_sales(ctx, key)
            self._submit_sale(
                ctx,
                key,
                reason,
                timing,
                transitions=full_exit_transitions.get(key, {}),
                allow_after_cancel_requested=True,
            )

        for key, sells in partial_sales.items():
            if key in full_exits:
                continue
            existing = positions.get(key)
            if existing is None:
                continue
            groups = {}
            for item in sells:
                if item["quantity"] > 0:
                    groups.setdefault(item["timing"], []).append(item)
            for timing, group in groups.items():
                quantity = min(existing.quantity, sum(item["quantity"] for item in group))
                if quantity <= 0:
                    continue
                reasons = list(dict.fromkeys(item["reason"] for item in group))
                reason = reasons[0] if len(reasons) == 1 else "+".join(reasons)
                self._submit_sale(
                    ctx,
                    key,
                    reason,
                    timing,
                    quantity=quantity,
                    transitions=_merge_transitions(group),
                )

        if not self._gate_open:
            return

        max_positions = self.param_int("max_positions", 3)
        occupied_positions = set(positions) | set(self._pending_entries.values())
        free = max_positions - len(occupied_positions)

        readd_positions = []
        if self.params["readd_on_signal"]:
            pending_readd_assets = set(self._pending_readds.values())
            for key, position in positions.items():
                rules = self._positions.get(key)
                if (
                    key not in full_exits
                    and rules is not None
                    and rules.rearm
                    and key not in pending_readd_assets
                    and ctx.trade_date > self._last_sell_dates.get(key, "")
                    and not self._has_pending_sale(key)
                ):
                    readd_positions.append((key, position))

        if free <= 0 and not readd_positions:
            return

        candidate_rows = self.select_candidates(ctx)
        eligible_assets = {
            str(row["asset"])
            for row in candidate_rows
            if ctx.trade_date > self._last_sell_dates.get(str(row["asset"]), "")
        }

        for key, position in readd_positions:
            self._queue_readd(ctx, key, position.quantity, eligible_assets)

        if free <= 0:
            return
        candidates = [
            (str(row["asset"]), str(row["code"]))
            for row in candidate_rows
            if str(row["asset"]) not in occupied_positions
            and ctx.trade_date > self._last_sell_dates.get(str(row["asset"]), "")
        ]

        if not candidates:
            return
        rng = random.Random(f"{self.param_int('seed', 42)}:{ctx.trade_date}")
        picked = rng.sample(candidates, k=min(free, len(candidates)))
        for key, _code in picked:
            order_id = ctx.buy(
                key,
                weight=1.0 / max_positions,
                book_id=_BOOK,
                reason="b1_entry",
                timing="same_close",
                tif="DAY",
            )
            self._pending_entries[order_id] = key

    def _position_indicator_row(
        self,
        ctx: Any,
        asset: AssetRef,
    ) -> tuple[_PositionIndicatorState, dict[str, Any] | None]:
        key = asset.key
        state = self._position_indicators.get(key)
        if state is not None and state.last_date is not None and ctx.trade_date < state.last_date:
            state = None
            self._position_indicators.pop(key, None)
        after = state.last_date if state is not None else None
        history = ctx.history(asset, after=after)
        if state is None:
            if history.empty:
                return _PositionIndicatorState(), None
            state = _PositionIndicatorState()
            self._position_indicators[key] = state
        state.advance(history)
        latest = state.latest_row
        if latest is None or str(latest["trade_date"]) != ctx.trade_date:
            return state, None
        return state, latest

    def _full_exit_timing(self, reason: str, amv_exit: str | None) -> str:
        if reason in {"amv_ma_break", "amv_stop", "amv_two_day"}:
            if self.params["amv_crash_same_day"] and amv_exit is not None:
                return "same_close"
            return "next_open" if self.params["amv_exit_timing"] == "open" else "next_close"
        return "same_close"

    def _has_pending_sale(
        self,
        asset: str,
        timing: str | None = None,
        *,
        include_cancel_requested: bool = True,
    ) -> bool:
        return any(
            item["asset"] == asset
            and (timing is None or item["timing"] == timing)
            and (include_cancel_requested or not item.get("cancel_requested", False))
            for item in self._pending_sales.values()
        )

    def _has_pending_sale_reason(self, reason: str) -> bool:
        return any(reason in item["reason"].split("+") for item in self._pending_sales.values())

    def _submit_sale(
        self,
        ctx: Any,
        asset: str,
        reason: str,
        timing: str,
        *,
        quantity: float | None = None,
        transitions: dict[str, bool] | None = None,
        allow_after_cancel_requested: bool = False,
    ) -> str | None:
        if self._has_pending_sale(
            asset,
            timing,
            include_cancel_requested=not allow_after_cancel_requested,
        ):
            return None
        order_id = ctx.sell(
            asset,
            quantity=quantity,
            book_id=_BOOK,
            reason=reason,
            timing=timing,
            tif="DAY",
        )
        self._pending_sales[order_id] = {
            "asset": asset,
            "reason": reason,
            "timing": timing,
            "transitions": dict(transitions or {}),
            "applied": False,
        }
        return order_id

    def _cancel_pending_partial_sales(self, ctx: Any, asset: str) -> None:
        partial_reasons = {"amv_fast", "amv_trim", "white_trim", "shadow_bear", "shadow_bull_ma5"}
        for order_id, item in tuple(self._pending_sales.items()):
            if item["asset"] == asset and partial_reasons.intersection(item["reason"].split("+")):
                if not item.get("cancel_requested", False):
                    item["cancel_requested"] = True
                    ctx.cancel_order(order_id)

    def _queue_readd(self, ctx: Any, asset: str, quantity: float, eligible_assets: set[str]) -> None:
        rules = self._positions.get(asset)
        if rules is None or not rules.rearm or asset in self._pending_readds.values():
            return
        if asset not in eligible_assets or ctx.trade_date <= self._last_sell_dates.get(asset, ""):
            return
        if self._has_pending_sale(asset):
            return
        needed = ctx.normalize_quantity(max(0.0, rules.slot_quantity - quantity))
        if needed <= 0:
            return
        order_id = ctx.buy(
            asset,
            quantity=needed,
            book_id=_BOOK,
            reason="b1_readd",
            timing="same_close",
            tif="DAY",
        )
        self._pending_readds[order_id] = asset


def _gate_signal(amv: pd.Series, params: dict[str, Any]) -> tuple[bool, str | None]:
    if len(amv) < 2:
        return False, None
    current = float(amv.iloc[-1])
    previous = float(amv.iloc[-2])
    if not math.isfinite(current) or not math.isfinite(previous) or previous <= 0:
        return False, None
    pct = (current / previous - 1.0) * 100.0
    previous_pct = 0.0
    if len(amv) >= 3 and float(amv.iloc[-3]) > 0:
        previous_pct = (previous / float(amv.iloc[-3]) - 1.0) * 100.0
    entry = pct >= float(params["entry_threshold"]) or (
        pct + previous_pct >= float(params["entry_threshold"])
        and pct >= float(params["entry_floor"])
    )
    if len(amv) >= int(params["ma_window"]):
        ma = float(amv.iloc[-int(params["ma_window"]):].mean())
        if current < ma:
            return entry, "amv_ma_break"
    if pct <= float(params["amv_stop"]):
        return entry, "amv_stop"
    if (
        float(params["two_day_exit"]) > 0
        and float(params["two_day_floor"]) > 0
        and pct + previous_pct <= -float(params["two_day_exit"])
        and pct <= -float(params["two_day_floor"])
    ):
        return entry, "amv_two_day"
    return entry, None


def _pct_change(series: pd.Series) -> float:
    if len(series) < 2:
        return 0.0
    previous = float(series.iloc[-2])
    current = float(series.iloc[-1])
    return (current / previous - 1.0) * 100.0 if previous else 0.0


def _below_average(series: pd.Series, window: int) -> bool:
    if window <= 0 or len(series) < window:
        return False
    return float(series.iloc[-1]) < float(series.iloc[-window:].mean())


def _candidate_pct(ctx: Any, asset: str, current: float, close_values: pd.Series) -> float:
    """Read two bars normally; search the prefix only if the prior bar is null."""
    previous = close_values.iloc[-2] if len(close_values) >= 2 else np.nan
    if pd.isna(previous):
        prefix = ctx.history(asset)
        if prefix.empty or "close" not in prefix:
            return float("nan")
        earlier = pd.to_numeric(prefix["close"], errors="coerce").iloc[:-1].dropna()
        if earlier.empty:
            return float("nan")
        previous = earlier.iloc[-1]
    with np.errstate(divide="ignore", invalid="ignore"):
        return float((np.float64(current) / np.float64(previous) - 1.0) * 100.0)


def _shadow_mode(
    row: dict[str, Any],
    previous_row: dict[str, Any] | None,
    params: dict[str, Any],
) -> str | None:
    if previous_row is None:
        return None
    values = [
        _number(row.get("high")),
        _number(row.get("low")),
        _number(row.get("open")),
        _number(row.get("close")),
        _number(row.get("volume")),
        _number(row.get("volume_ma20")),
        _number(row.get("high60")),
        _number(previous_row.get("close")),
    ]
    if any(value is None or value <= 0 for value in values):
        return None
    high, low, open_price, close, volume, volume_ma20, high60, previous = values
    if volume < float(params["shadow_vol_mult"]) * volume_ma20:
        return None
    if high < float(params["shadow_high_ratio"]) * high60:
        return None
    span = (high - low) / previous * 100.0
    upper = (high - max(close, open_price)) / previous * 100.0
    lower = (min(close, open_price) - low) / previous * 100.0
    body = abs(close - open_price) / previous * 100.0
    if (
        span < float(params["shadow_range_min"])
        or upper < float(params["shadow_shadow_min"])
        or lower < float(params["shadow_shadow_min"])
        or (span > 0 and body / span > float(params["shadow_body_ratio"]))
    ):
        return None
    return "bull" if close > open_price else "bear"


def _fractional_lot(ctx: Any, quantity: float, fraction: float) -> float:
    return ctx.normalize_quantity(
        quantity * fraction,
        available_quantity=quantity,
        below_minimum="all",
    )


def _amv_half_trim(ctx: Any, quantity: float) -> float:
    return ctx.normalize_quantity(
        quantity * 0.5,
        available_quantity=quantity,
        allow_full_exit=False,
    )


def _slot_trim_quantity(ctx: Any, slot_quantity: float, current_quantity: float) -> float:
    return ctx.normalize_quantity(
        slot_quantity / 3.0,
        available_quantity=current_quantity,
        below_minimum="all",
    )


def _held_days(ctx: Any, entry_date: str) -> int:
    series = ctx.series("amv")
    dates = [str(value) for value in series.index]
    return sum(entry_date < value <= ctx.trade_date for value in dates)


def _number(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _merge_transitions(items: list[dict[str, Any]]) -> dict[str, bool]:
    merged: dict[str, bool] = {}
    for item in items:
        for name, enabled in item["transitions"].items():
            merged[name] = merged.get(name, False) or bool(enabled)
    return merged


__all__ = ["B1GateV5DecisionStrategy"]
