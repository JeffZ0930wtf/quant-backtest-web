"""买入和补仓时检查收盘价，窗口为零时直接放行。"""

from strategies.blocks._settings import Controls
from strategies.blocks._prices import above_average


ENTRY_MA = Controls(
    defaults={
        "entry_ma": 0,
    },
    fields={
        "entry_ma": {"label": "买入要求收盘高于均线", "unit": "日", "min": 0, "step": 1, "type": "integer",
            "description": "0 关闭。只检查新买和补回，持有期间不以此卖出。"},
    },
)


def allow_entry(ctx, asset, window):
    return not window or above_average(ctx, asset, window)
