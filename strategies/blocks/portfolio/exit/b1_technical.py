"""B1 个股止损、放量长阴、长影线和连续破线决策。持有条件由调用方提供。"""

from __future__ import annotations

from typing import Any

from app.market.scope import AssetRef
from strategies.blocks._settings import Controls
from strategies.blocks.portfolio.exit.b1_indicators import position_row, _number
from strategies.blocks.portfolio.b1_orders import PositionRules


TECHNICAL_EXITS = Controls(
    defaults={
        "stock_exits": True,
        "stop_loss": 10.0,
        "white_trim": True,
        "readd_on_signal": True,
        "big_drop": 0.0,
        "big_vol_mult": 2.0,
        "shadow_exit": True,
        "shadow_bear_trim": 0.6667,
        "shadow_vol_mult": 2.0,
        "shadow_range_min": 6.0,
        "shadow_shadow_min": 2.0,
        "shadow_body_ratio": 0.45,
        "shadow_high_ratio": 0.97,
    },
    fields={
        "stock_exits": {"label": "启用个股技术退出", "type": "boolean", "description": "控制止损、均线和量价退出。持有期限与市场退出单独设置。"},
        "stop_loss": {"label": "连续收盘止损", "unit": "%", "group": "个股退出", "type": "percent", "step": 0.1, "description": "连续两次收盘收益不高于该亏损门槛时退出。0 表示不触发。"},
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
    },
    visible_when={k: {"stock_exits": ["true"]} for k in (
        "stop_loss", "white_trim", "readd_on_signal", "big_drop", "big_vol_mult", "shadow_exit",
        "shadow_bear_trim", "shadow_vol_mult", "shadow_range_min", "shadow_shadow_min",
        "shadow_body_ratio", "shadow_high_ratio")},
)


def plan_stock_exits(ctx, positions, params, rules_by_asset, indicators, plan, allow_hold):
    full_exits, partial_sales = plan.full, plan.partial
    for key, position in positions.items():
        if key in full_exits:
            continue
        asset = AssetRef.parse(key)
        indicator_state, row = position_row(ctx, asset, indicators)
        if row is None:
            continue
        rules = rules_by_asset.get(key)
        if rules is None:
            rules = PositionRules(position.entry_date, position.quantity)
            rules_by_asset[key] = rules
        price = _number(row.get("close"))
        if price is None or price <= 0:
            continue
        current_quantity = position.quantity
        sells = partial_sales.setdefault(key, [])
        projected_quantity = max(0.0, current_quantity - sum(item["quantity"] for item in sells))
        entry_price = position.entry_price
        cumulative = (price / entry_price - 1.0) * 100.0 if entry_price > 0 else 0.0
        hold = allow_hold(ctx, rules, cumulative)
        if not params["stock_exits"]:
            if not hold:
                full_exits[key] = "hold_3d"
            continue

        why: str | None = None
        stop_loss = float(params["stop_loss"])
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
            and float(params["big_drop"]) < 0
            and volume is not None
            and volume_ma5 is not None
            and volume_ma5 > 0
            and volume >= float(params["big_vol_mult"]) * volume_ma5
            and daily_pct is not None
            and daily_pct <= float(params["big_drop"])
        ):
            why = "big_drop"

        if why is None and params["shadow_exit"] and rules.shadow_mode is None:
            mode = _shadow_mode(row, indicator_state.previous_row, params)
            if mode is not None:
                rules.shadow_mode = mode
        if why is None and rules.shadow_mode == "bear" and rules.shadow_stage == 0:
            quantity = _fractional_lot(
                ctx, projected_quantity, float(params["shadow_bear_trim"])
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

        if why is None and params["white_trim"] and rules.below_white >= 2 and projected_quantity > 0:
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
        if why is None and not hold:
            why = "hold_3d"

        if why is not None:
            full_exits[key] = why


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


def _slot_trim_quantity(ctx: Any, slot_quantity: float, current_quantity: float) -> float:
    return ctx.normalize_quantity(
        slot_quantity / 3.0,
        available_quantity=current_quantity,
        below_minimum="all",
    )
