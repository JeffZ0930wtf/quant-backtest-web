"""0AMV 多指数决策策略。

数据与候选：requirements() 按 sleeves 声明指数/ETF 价格和 AMV 序列，价格来自
仓库日线并遵从本次请求的复权范围；预热长度为 max(ma_window + 2, 3)。组合资产
是固定引用标的，不做候选筛选。sleeves 写作 code:weight 列表，正权重会归一化。

决策价格与顺序：每个收盘回调以 AMV 序列的最近已完成值计算日变化百分比。入场
条件是单日变化 >= entry_threshold，或连续两日变化之和 >= entry_threshold 且
今日变化 >= entry_floor。退出先检查单日 AMV 跌幅 amv_stop，再检查两日跌幅
two_day_exit/two_day_floor，最后检查当前 AMV 是否低于 ma_window 日均值；有任一
AMV 退出信号时该日不再入场。另以持有期间已观察到的最高收盘价为峰值，当前收盘
低于峰值 * (1 - peak_stop) 时触发止损；不使用当日最低价或盘中高点。

退出优先级与组合模式：AMV 单日/两日退出在 same_close 提交卖出；均线跌破通常
在 next_open 提交。若均线退出时该标的同时触发峰值止损，则该标的改为 same_close。
无 AMV 退出信号时，峰值止损仍在 same_close 单独提交。none 模式以每个 sleeve 为
独立 book；daily 模式在 main book 提交完整组合目标，AMV 单日/两日退出以空目标
same_close 清仓，均线退出逐标的提交。daily 持仓按归一化 sleeves 权重再平衡；当日
已有实际退出成交后，新目标改在 next_open 生效。所有策略订单显式使用 DAY；每个
订单的 timing 由本策略上述规则指定，撮合价格和成交结果由引擎执行。

成交反馈：on_order 只在订单进入 filled/canceled/rejected/expired 终态时清除对应
待执行标记。on_fill 以真实成交维护峰值、最后退出日期和 peak_stop 后的 sleeve
禁入状态；同日退出后再次入场延至 next_open。买入成交重置退出日，收盘买入可用
成交价初始化峰值；next_open 买入等观察到首个持有日收盘后再初始化。卖至空仓才
清除峰值并登记退出日期；部分成交不冒充全部退出。peak_stop 全退后该 sleeve 暂停
入场；后续 AMV 入场信号才清除禁入标记并允许重新分配。

参数（百分比参数以 100 表示 100%，peak_stop 除外）：sleeves 为标的与相对权重；
entry_threshold=4.0、entry_floor=2.0 是 AMV 单日/两日入场百分比阈值；
peak_stop=0.03 是相对最高持有收盘价的回撤比例（默认 3%）；ma_window=10 是 AMV
均线日数；amv_stop=-2.3 是单日 AMV 跌幅百分比；two_day_exit=3.4 是两日跌幅之和
的绝对阈值，two_day_floor=1.5 是今日跌幅阈值；rebalance 只能为 none 或 daily。

Helpers：_parse_sleeves 校验标的、非负权重并归一化；_today_close 只返回当前交易日
的有效正收盘价；_sleeve_code 只映射已声明资产。费用、结算、整手与成交规则由回测
环境和引擎提供；执行时点及 DAY 有效期由策略按订单显式声明。
"""

from __future__ import annotations

import math
from typing import Any

from app.backtest.orders import BookSpec
from app.backtest.strategy import DecisionStrategy
from app.backtest.data import BarRequest, DataRequirements


KEY = "0AMV_multidx"
LABEL = '活跃市值多指数组合'
_DEFAULT_SLEEVES = "idx2000:0.7,idx500:0.2,idx300:0.1"
_REFERENCE_ASSETS = {
    "idx2000": "index:932000.CSI",
    "idx500": "index:000905.SH",
    "idx300": "index:000300.SH",
    "etf512100_qfq": "etf:512100.SH",
    "etf510300": "etf:510300.SH",
    "etf510500": "etf:510500.SH",
}


class AmvV5PortfolioDecisionStrategy(DecisionStrategy):
    key = KEY
    label = LABEL
    description = "按 0AMV 信号管理中证 2000、500 与 300 指数仓位。"
    default_params = {
        "sleeves": _DEFAULT_SLEEVES,
        "entry_threshold": 4.0,
        "entry_floor": 2.0,
        "peak_stop": 0.03,
        "ma_window": 10,
        "amv_stop": -2.3,
        "two_day_exit": 3.4,
        "two_day_floor": 1.5,
        "rebalance": "none",
    }
    ui = {
        "parameters": {
            "sleeves": {
                "label": "指数权重", "group": "组合配置", "type": "weights", "scale": 100,
                "options": [
                    {"value": "idx2000", "label": "中证2000"},
                    {"value": "idx500", "label": "中证500"},
                    {"value": "idx300", "label": "沪深300"},
                ],
                "description": "分别设置三个指数的组合权重；可填 0，至少一个权重需大于 0。",
            },
            "entry_threshold": {"label": "0AMV 入场阈值", "unit": "%", "group": "0AMV 入场", "type": "percent", "step": 0.1, "description": "单日涨幅门槛，或与前一日合计的两日门槛。"},
            "entry_floor": {"label": "两日入场当日下限", "unit": "%", "group": "0AMV 入场", "type": "percent", "step": 0.1, "description": "两日累计条件成立时，今日至少需要的涨幅。"},
            "peak_stop": {"label": "峰值回撤止损", "unit": "%", "group": "退出规则", "type": "ratio_percent", "scale": 100, "min": 0, "max": 100, "step": 0.1, "description": "相对持有期间最高收盘价的回撤比例；0 关闭。"},
            "ma_window": {"label": "0AMV 均线窗口", "unit": "交易日", "group": "退出规则", "type": "integer", "min": 1, "step": 1, "description": "0AMV 均线退出与数据预热窗口。"},
            "amv_stop": {"label": "0AMV 单日退出", "unit": "%", "group": "退出规则", "type": "percent", "step": 0.1, "description": "单日跌幅达到此值时触发退出。"},
            "two_day_exit": {"label": "0AMV 两日累计退出", "unit": "%", "group": "退出规则", "type": "percent", "step": 0.1, "description": "两日累计跌幅阈值；正数代表跌幅绝对值。0 关闭。"},
            "two_day_floor": {"label": "两日退出当日下限", "unit": "%", "group": "退出规则", "type": "percent", "step": 0.1, "description": "两日累计条件成立时，今日至少需要的跌幅绝对值。0 关闭。"},
            "rebalance": {"label": "组合调仓方式", "group": "组合配置", "type": "select", "options": [{"value": "none", "label": "持有期间不再调仓"}, {"value": "daily", "label": "每日调整到目标权重"}], "description": "每日调仓模式将指数权重合并管理。"},
        },
    }
    _retired_params = {
        "amv_path": "AMV/calendar files are now declared by portable data requirements",
        "calendar_path": "AMV/calendar files are now declared by portable data requirements",
        "amv_exit_timing": "AMV exit rules declare their own timing; there is no global timing override",
        "initial_cash": "initial capital is an engine run setting",
    }

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        supplied = dict(params or {})
        retired = sorted(set(supplied) & self._retired_params.keys())
        if retired:
            key = retired[0]
            raise ValueError(f"{key} is retired: {self._retired_params[key]}")
        unknown = sorted(set(supplied) - self.default_params.keys())
        if unknown:
            raise ValueError(f"unsupported AMV parameters: {', '.join(unknown)}")
        super().__init__(supplied)
        self._sleeves = _parse_sleeves(self.params["sleeves"])
        if self.params["rebalance"] not in {"none", "daily"}:
            raise ValueError("rebalance must be 'none' or 'daily'")
        if int(self.params["ma_window"]) < 1:
            raise ValueError("ma_window must be positive")
        if float(self.params["peak_stop"]) < 0:
            raise ValueError("peak_stop must be nonnegative")
        self._peak_close: dict[tuple[str, str], float | None] = {}
        self._last_exit_date: dict[tuple[str, str], str] = {}
        self._inactive_sleeves: set[str] = set()
        self._pending_entries: dict[str, tuple[str, str]] = {}
        self._pending_exits: dict[str, tuple[str, str]] = {}
        self._pending_targets: set[str] = set()

    def requirements(self) -> DataRequirements:
        return DataRequirements(
            assets=tuple(_REFERENCE_ASSETS[code] for code, _ in self._sleeves),
            universe="explicit",
            price_source="warehouse",
            bars=BarRequest(("close",), max(int(self.params["ma_window"]) + 2, 3)),
            warmup_bars=max(int(self.params["ma_window"]) + 2, 3),
            series=("amv",),
        )

    def books(self) -> tuple[BookSpec, ...]:
        if self.params["rebalance"] == "daily":
            return (BookSpec(book_id="main", weight=1.0),)
        return tuple(BookSpec(book_id=code, weight=weight) for code, weight in self._sleeves)

    def on_order(self, ctx: Any, order: Any) -> None:
        if order.status in {"filled", "canceled", "rejected", "expired"}:
            self._pending_entries.pop(order.order_id, None)
            self._pending_exits.pop(order.order_id, None)
            self._pending_targets.discard(order.order_id)

    def on_fill(self, ctx: Any, fill: Any) -> None:
        key = (fill.book_id, fill.asset)
        phase = getattr(getattr(fill, "event_time", None), "phase", None)
        if phase is None:
            phase = getattr(getattr(ctx, "event_time", None), "phase", None)
        if fill.side == "buy":
            self._last_exit_date.pop(key, None)
            if key not in self._peak_close:
                self._peak_close[key] = float(fill.price) if phase == "close" else None
            elif phase == "close" and self._peak_close[key] is not None:
                self._peak_close[key] = max(float(self._peak_close[key]), float(fill.price))
            code = _sleeve_code(fill.asset)
            if code is not None:
                self._inactive_sleeves.discard(code)
        elif fill.position_after <= 1e-9:
            self._peak_close.pop(key, None)
            self._last_exit_date[key] = str(fill.trade_date)
            if fill.reason == "peak_stop":
                code = _sleeve_code(fill.asset)
                if code is not None:
                    self._inactive_sleeves.add(code)

    def on_close(self, ctx: Any) -> None:
        amv = ctx.series("amv")
        enter = False
        exit_reason = None
        pct = previous_pct = 0.0
        if len(amv) >= 2:
            current = float(amv.iloc[-1])
            previous = float(amv.iloc[-2])
            if math.isfinite(current) and math.isfinite(previous) and previous > 0:
                pct = (current / previous - 1.0) * 100.0
                if len(amv) >= 3 and float(amv.iloc[-3]) > 0:
                    previous_pct = (previous / float(amv.iloc[-3]) - 1.0) * 100.0
                enter = pct >= float(self.params["entry_threshold"]) or (
                    pct + previous_pct >= float(self.params["entry_threshold"])
                    and pct >= float(self.params["entry_floor"])
                )
                exit_reason = self._exit_reason(amv, pct, previous_pct)
        entry_signal = enter
        daily = self.params["rebalance"] == "daily"
        book_id = "main" if daily else None
        positions = tuple(ctx.positions(book_id))
        by_asset = {(position.book_id, position.asset): position for position in positions}
        peak_stops: set[str] = set()
        if float(self.params["peak_stop"]) > 0:
            for position in positions:
                close = _today_close(ctx, position.asset)
                if close is None:
                    continue
                key = (position.book_id, position.asset)
                peak = self._peak_close.get(key)
                if peak is None:
                    peak = close
                else:
                    peak = max(peak, close)
                self._peak_close[key] = peak
                if close <= peak * (1.0 - float(self.params["peak_stop"])):
                    peak_stops.add(position.asset)

        if exit_reason is not None:
            self._cancel_pending_entries(ctx)
            if daily:
                if exit_reason == "ma_break":
                    for position in positions:
                        is_peak_stop = position.asset in peak_stops
                        self._submit_exit(
                            ctx,
                            position.asset,
                            position.book_id,
                            "peak_stop" if is_peak_stop else exit_reason,
                            "same_close" if is_peak_stop else "next_open",
                        )
                else:
                    if not self._pending_targets:
                        order_id = ctx.target_weights(
                            {}, book_id="main", reason=exit_reason, timing="same_close", tif="DAY"
                        )
                        self._pending_targets.add(order_id)
            else:
                for position in positions:
                    self._submit_exit(
                        ctx,
                        position.asset,
                        position.book_id,
                        "peak_stop" if exit_reason == "ma_break" and position.asset in peak_stops else exit_reason,
                        "same_close"
                        if exit_reason != "ma_break" or position.asset in peak_stops
                        else "next_open",
                    )
            return

        if entry_signal:
            self._inactive_sleeves.clear()
        if daily:
            if self._pending_exits or self._pending_targets:
                return
            active_codes = {_sleeve_code(position.asset) for position in positions}
            active_codes.discard(None)
            if entry_signal:
                active_codes.update(code for code, _weight in self._sleeves)
            active = bool(active_codes)
            if active:
                weights: dict[str, float] = {}
                reason = "peak_stop" if peak_stops else ("amv_entry" if entry_signal else "daily_rebalance")
                for code, weight in self._sleeves:
                    asset = _REFERENCE_ASSETS[code]
                    weights[asset] = (
                        0.0
                        if asset in peak_stops or code in self._inactive_sleeves or code not in active_codes
                        else weight
                    )
                exited_today = any(
                    self._last_exit_date.get(("main", asset)) == ctx.trade_date
                    for asset in _REFERENCE_ASSETS.values()
                )
                order_id = ctx.target_weights(
                    weights,
                    book_id="main",
                    reason=reason,
                    timing="next_open" if exited_today else "same_close",
                    tif="DAY",
                )
                self._pending_targets.add(order_id)
        else:
            for code, _weight in self._sleeves:
                asset = _REFERENCE_ASSETS[code]
                position = by_asset.get((code, asset))
                if position is not None:
                    if asset in peak_stops:
                        self._submit_exit(ctx, asset, code, "peak_stop", "same_close")
                    continue
                if entry_signal and code not in self._inactive_sleeves and not self._entry_pending(asset, code):
                    timing = (
                        "next_open"
                        if self._last_exit_date.get((code, asset)) == ctx.trade_date
                        else "same_close"
                    )
                    order_id = ctx.buy(
                        asset,
                        weight=1.0,
                        book_id=code,
                        reason="amv_entry",
                        timing=timing,
                        tif="DAY",
                    )
                    self._pending_entries[order_id] = (code, asset)

    def on_bar(self, ctx: Any) -> None:
        """Keep direct callers of the old callback on the explicit close path."""
        self.on_close(ctx)

    def _entry_pending(self, asset: str, book_id: str) -> bool:
        return any(value == (book_id, asset) for value in self._pending_entries.values())

    def _cancel_pending_entries(self, ctx: Any) -> None:
        for order_id in tuple(self._pending_entries):
            ctx.cancel_order(order_id)

    def _submit_exit(self, ctx: Any, asset: str, book_id: str, reason: str, timing: str) -> None:
        if any(value == (book_id, asset) for value in self._pending_exits.values()):
            return
        order_id = ctx.sell(
            asset,
            book_id=book_id,
            reason=reason,
            timing=timing,
            tif="DAY",
        )
        self._pending_exits[order_id] = (book_id, asset)

    def _exit_reason(self, amv, pct: float, previous_pct: float) -> str | None:
        if pct <= float(self.params["amv_stop"]):
            return "amv_stop"
        two_day_exit = float(self.params["two_day_exit"])
        two_day_floor = float(self.params["two_day_floor"])
        if (
            two_day_exit > 0
            and two_day_floor > 0
            and pct + previous_pct <= -two_day_exit
            and pct <= -two_day_floor
        ):
            return "amv_two_day"
        window = int(self.params["ma_window"])
        if len(amv) >= window:
            ma = float(amv.iloc[-window:].mean())
            current = float(amv.iloc[-1])
            if current < ma:
                return "ma_break"
        return None


def _parse_sleeves(text: Any) -> tuple[tuple[str, float], ...]:
    raw = str(text or "").replace("，", ",").replace("；", ",").replace(";", ",")
    parsed: list[tuple[str, float]] = []
    seen: set[str] = set()
    for part in raw.split(","):
        item = part.strip()
        if not item:
            continue
        code, separator, value = item.partition(":")
        code = code.strip()
        if not separator or code not in _REFERENCE_ASSETS or code in seen:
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


def _today_close(ctx: Any, asset: str) -> float | None:
    history = ctx.history(asset, bars=1)
    if history.empty or str(history.iloc[-1].get("trade_date")) != ctx.trade_date:
        return None
    try:
        close = float(history.iloc[-1].get("close"))
    except (TypeError, ValueError):
        return None
    return close if math.isfinite(close) and close > 0 else None


def _sleeve_code(asset: str) -> str | None:
    return next((code for code, key in _REFERENCE_ASSETS.items() if key == asset), None)


__all__ = ["AmvV5PortfolioDecisionStrategy"]
