"""按择时信号生成清仓或减半计划。冲突优先级和最终下单时点由主策略处理。"""

from typing import Any

import pandas as pd

from strategies.blocks._settings import Controls


AMV_TRIM = Controls(
    defaults={
        "amv_liquidate": True,
        "amv_exit_timing": "close",
        "amv_exit_mode": "full",
        "amv_trim_ma": 10,
        "amv_crash_same_day": False,
        "amv_fast_ma": 0,
    },
    fields={
        "amv_liquidate": {"label": "0AMV 信号全退", "group": "0AMV 退出", "type": "boolean", "description": "信号关闭 gate 时是否清仓。"},
        "amv_fast_ma": {"label": "0AMV 快线减半", "unit": "交易日", "group": "0AMV 减仓", "type": "integer", "min": 0, "step": 1, "description": "低于该窗口均线时减半；0 关闭。"},
        "amv_exit_mode": {"label": "0AMV 退出方式", "group": "0AMV 退出", "type": "select", "options": [{"value": "full", "label": "全部退出"}, {"value": "trim", "label": "按均线减仓"}], "description": "选择 0AMV 退出信号触发后的持仓处理方式。"},
        "amv_trim_ma": {"label": "0AMV 减仓均线", "unit": "交易日", "group": "0AMV 减仓", "type": "integer", "min": 1, "step": 1, "description": "trim 模式的持仓减仓均线窗口。"},
        "amv_exit_timing": {"label": "0AMV 全退时点", "group": "0AMV 退出", "type": "select", "options": [{"value": "open", "label": "下一交易日开盘"}, {"value": "close", "label": "下一交易日收盘"}], "description": "全退订单使用的执行时点。"},
        "amv_crash_same_day": {"label": "AMV 退出同日成交", "group": "0AMV 退出", "type": "boolean", "description": "启用后，所有 AMV 退出（包括均线退出）改为同日收盘全退。"},
    },
    visible_when={k: {"timing_model": ["amv", "opening_bias"]} for k in (
        "amv_liquidate", "amv_exit_timing", "amv_exit_mode", "amv_trim_ma", "amv_crash_same_day", "amv_fast_ma")},
)


def plan_market_exits(ctx, positions, market, amv, params, orders, plan):
    amv_exit = market.exit_reason
    full_exits, partial_sales = plan.full, plan.partial
    if not positions:
        orders.fast_trimmed = False
    current_amv = float(amv.iloc[-1]) if len(amv) else float("nan")
    fast_ma = int(params["amv_fast_ma"])
    if params["timing_model"] != "always" and positions and fast_ma > 0 and len(amv) >= fast_ma:
        fast_level = float(amv.iloc[-fast_ma:].mean())
        if current_amv >= fast_level:
            orders.fast_trimmed = False
        elif not orders.fast_trimmed and not orders.has_pending_sale_reason("amv_fast"):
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

    if amv_exit is not None and params["amv_liquidate"]:
        if params["amv_crash_same_day"]:
            # Compatibility with the archived `flag and exits[i]` predicate:
            # every AMV exit reason, including MA break, is same-close.
            for key in positions:
                full_exits[key] = amv_exit
        elif params["amv_exit_mode"] == "full":
            for key in positions:
                full_exits[key] = amv_exit
        else:
            current_pct = _pct_change(amv)
            if current_pct <= float(params["amv_stop"]):
                for key in positions:
                    full_exits[key] = "amv_stop"
            elif _below_average(amv, int(params["amv_trim_ma"])):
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
                                "timing": "same_close" if params["amv_crash_same_day"] else "next_close",
                                "transitions": {},
                            }
                        )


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


def _amv_half_trim(ctx: Any, quantity: float) -> float:
    return ctx.normalize_quantity(
        quantity * 0.5,
        available_quantity=quantity,
        allow_full_exit=False,
    )
