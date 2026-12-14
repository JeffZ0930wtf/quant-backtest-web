"""策略编写接口：用户在网页上编辑的代码，继承这里的 :class:`Strategy`。

设计原则
--------
引擎只负责「撮合 + 记账 + 绩效」，**选什么标的、何时买、买多少、何时卖，
全部由策略决定**。策略通过 ``ctx`` 下达「目标权重」或「数量」委托：

    class MyStrategy(Strategy):
        key = "my-strategy"          # 唯一标识（保存时由文件名校验）
        label = "我的策略"

        def on_start(self, ctx):
            ctx.log("开始回测", ctx.start_date, "→", ctx.end_date)

        def on_bar(self, ctx):
            # 每天收盘后调用一次；此刻当天 OHLCV 已经完整
            px = ctx.close("etf:512100.SH")
            ma = ctx.history("etf:512100.SH", 20)["close"].mean()
            if not ctx.in_position("etf:512100.SH") and px > ma:
                ctx.target_weights({"etf:512100.SH": 1.0})   # 次日开盘满仓
            elif ctx.in_position("etf:512100.SH") and px < ma:
                ctx.close_all()                              # 次日开盘清仓

执行语义（固定，策略不能改）：

* ``ctx.target_weights(...)`` / ``ctx.buy(...)`` / ``ctx.sell(...)`` 默认
  ``when="next_open"``：T 日收盘出决策，**T+1 开盘成交**，无未来函数。
* ``ctx.target_weights(..., when="close")``：T 日收盘价立即成交（用于
  「14:50 盘中确认」这类信号；回测里等价于按当日收盘价成交）。
* ``ctx.stop(asset, price)``：设置次日**盘中**止损价，若次日最低价触及则
  按 ``max(止损价, 开盘价)`` 成交（跳空低开按开盘价）。
* 买入按整手（100 股）向下取整，卖出清仓可卖零股；停牌（成交量为 0）与
  一字板（最高=最低且涨跌幅 ≥9.5%）当日不可成交，委托顺延到下一交易日。
* 同一标的同一方向重复下单以最后一次为准。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class Order:
    """策略下达的一条委托（一般不需要自己构造，用 ctx 上的方法即可）。"""

    asset: str
    side: str  # "buy" | "sell"
    when: str = "next_open"  # "next_open" | "close"
    weight: Optional[float] = None  # 目标权重（0~1），与 quantity 二选一
    quantity: Optional[float] = None  # 目标持股数量（股）
    reason: str = "signal"
    #: 允许在一字涨停时买入（默认不允许；放开后成交原因记为 `limit_up_open`）
    allow_limit_up: bool = False


class Strategy:
    """所有策略的基类。子类至少要实现 :meth:`on_bar`。"""

    key: str = ""
    label: str = ""
    description: str = ""
    #: 默认参数（网页上会自动生成表单；运行时用请求里的 params 覆盖）
    params: Dict[str, Any] = {}

    def __init__(self, params: Optional[Dict[str, Any]] = None) -> None:
        merged = dict(self.params)
        if params:
            merged.update({k: v for k, v in params.items() if v is not None})
        self.params = merged

    # --- 生命周期 -----------------------------------------------------
    def on_start(self, ctx: "Any") -> None:  # noqa: D401 - 可选钩子
        """回测开始前调用一次。"""

    def on_bar(self, ctx: "Any") -> None:
        """每个交易日收盘后调用一次（必须实现）。"""
        raise NotImplementedError

    def on_finish(self, ctx: "Any") -> None:
        """回测结束后调用一次。"""

    # --- 参数 ---------------------------------------------------------
    def param(self, name: str, default: Any = None) -> Any:
        value = self.params.get(name, default)
        return default if value is None else value

    def param_float(self, name: str, default: float) -> float:
        try:
            return float(self.param(name, default))
        except (TypeError, ValueError):
            return default

    def param_int(self, name: str, default: int) -> int:
        try:
            return int(float(self.param(name, default)))
        except (TypeError, ValueError):
            return default


class PresetStrategy(Strategy):
    """内置策略的参数包装；回测入口会整段执行 base。"""

    base: str = ""
    universe: list[str] = []

    def __init__(self, params: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(params)
        self.universe = [str(item) for item in (type(self).universe or []) if str(item).strip()]

    @property
    def ui_kind(self) -> str:
        return self.base

    def validate_base(self) -> None:
        from app.strategy.registry import get_strategy

        get_strategy(self.base, dict(self.params))

    def run_backtest(self, context: Any, initial_cash: float) -> Any:
        from dataclasses import fields, is_dataclass, replace

        from app.strategy.base import StrategyType
        from app.strategy.registry import get_strategy

        spec = get_strategy(self.base, dict(self.params))
        inner = spec.strategy
        if is_dataclass(inner) and "initial_cash" in {field.name for field in fields(inner)}:
            inner = replace(inner, initial_cash=float(initial_cash))
        if getattr(spec, "strategy_type", None) is StrategyType.SIGNAL:
            from app.backtest.engine import BacktestEngine

            return BacktestEngine(initial_cash=initial_cash).run(inner, context.scope, context.market_data)
        return inner.run(context)

    def on_bar(self, ctx: Any) -> None:
        raise NotImplementedError("PresetStrategy 只能整段执行 base；要写逐日逻辑请继承 Strategy。")


@dataclass
class Bar:
    """单根 K 线（只读快照）。"""

    trade_date: str
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    amount: float = 0.0
    prev_close: float = 0.0
    extra: Dict[str, float] = field(default_factory=dict)

    @property
    def change(self) -> float:
        if not self.prev_close:
            return 0.0
        return self.close / self.prev_close - 1.0


__all__ = ["Order", "Strategy", "PresetStrategy", "Bar"]
