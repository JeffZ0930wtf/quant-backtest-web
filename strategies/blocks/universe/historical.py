"""Bind historical sources and refresh cadence to a named strategy pool."""

from app.backtest.data import PoolRequest
from app.universe.timeline import compile_pool
from strategies.blocks._settings import Controls


HISTORICAL = Controls(
    defaults={"pool_mode": "unrestricted", "pool_index": "000300.SH", "pool_industry": "801080.SI",
              "pool_expression": "", "pool_frequency": "daily"},
    fields={
        "pool_mode": {"label": "历史标的池", "type": "select", "options": [
            {"value": key, "label": label} for key, label in [
                ("unrestricted", "全市场（原范围）"), ("members", "指数成分股"), ("sw", "申万行业成分股"),
                ("intersection", "指数与行业交集"), ("expression", "组合表达式")]],
            "description": "只限制新仓与补仓。板块和轮动名单继续取交集，出池不强制卖出。"},
        "pool_index": {"label": "成分指数", "type": "select", "catalog": "members",
                       "options": [{"value": "000300.SH", "label": "沪深300"}],
                       "description": "月度快照，次日起使用。超过 45 日未更新则暂停准入。"},
        "pool_industry": {"label": "申万行业", "type": "select", "catalog": "sw",
                          "options": [{"value": "801080.SI", "label": "电子"}],
                          "description": "申万 2021 分类，最早从 2021 年 12 月起按进出区间还原。"},
        "pool_expression": {"label": "组合表达式", "type": "text", "allow_empty": True,
                            "description": "如 (members:000300.SH | members:000905.SH) & sw:801080.SI。支持并集 |、交集 & 和差集 -。"},
        "pool_frequency": {"label": "刷新周期", "type": "select", "options": [
            {"value": k, "label": v} for k, v in [("daily", "每日"), ("weekly", "每周首个交易日"), ("monthly", "每月首个交易日")]]},
    },
    visible_when={
        "pool_index": {"pool_mode": ["members", "intersection"]},
        "pool_industry": {"pool_mode": ["sw", "intersection"]},
        "pool_expression": {"pool_mode": ["expression"]},
        "pool_frequency": {"pool_mode": ["members", "sw", "intersection", "expression"]},
    },
)


def stock_pools(params):
    mode = params["pool_mode"]
    if mode == "unrestricted":
        return ()
    index, industry = "members:" + params["pool_index"], "sw:" + params["pool_industry"]
    expression = {"members": index, "sw": industry, "intersection": f"{index} & {industry}",
                  "expression": params["pool_expression"]}.get(mode)
    if not expression:
        raise ValueError("请选择历史标的池或填写组合表达式")
    for token in compile_pool(expression):
        if ":" in token and token != "all:stock" and not token.startswith(("members:", "sw:", "stock:")):
            raise ValueError("B1 仅支持股票类标的池")
    return (PoolRequest("eligible", expression, params["pool_frequency"]),)
