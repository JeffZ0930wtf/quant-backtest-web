"""均线筛选只返回候选，不处理已有头寸。"""

from strategies.blocks._settings import Controls
from strategies.blocks._prices import above_average


INDEX_FILTER = Controls(
    defaults={
        "selection_ma": 0,
    },
    fields={
        "selection_ma": {"label": "指数收盘高于均线", "unit": "日", "min": 0, "step": 1, "type": "integer",
            "description": "0 表示全部通过。只约束建仓，未入选的指数保留原有退出规则。"},
    },
)


def select_indices(ctx, assets, window):
    if not window:
        return set(assets)
    return {key for key in assets if above_average(ctx, key, window)}
