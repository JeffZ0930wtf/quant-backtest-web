"""期限内曾达到目标即允许继续持有，未达到时按原策略的交易日序列计算期限。"""

from strategies.blocks._settings import Controls


MINIMUM_GAIN = Controls(
    defaults={
        "hold_days_enabled": True,
        "hold_days": 999,
        "min_gain": 3.0,
    },
    fields={
        "hold_days_enabled": {"label": "启用期限退出", "group": "个股退出", "type": "boolean", "description": "未达到最低涨幅时，达到持有期限后退出。"},
        "hold_days": {"label": "持有期限", "unit": "交易日", "group": "个股退出", "type": "integer", "min": 0, "step": 1, "description": "从买入日之后计算；999 保留为 999 个交易日。"},
        "min_gain": {"label": "期限内最低涨幅", "unit": "%", "group": "个股退出", "type": "percent", "step": 0.1, "description": "持仓期间至少达到的涨幅；期限到达时仍低于此值才退出。"},
    },
    visible_when={k: {"hold_days_enabled": ["true"]} for k in ("hold_days", "min_gain")},
)


def allow_hold(rules, cumulative, params, trading_days, today):
    if not params["hold_days_enabled"]:
        return True
    if cumulative >= float(params["min_gain"]):
        rules.reached = True
    if rules.reached:
        return True
    elapsed = sum(rules.entry_date < str(day) <= today for day in trading_days)
    return elapsed < int(params["hold_days"])
