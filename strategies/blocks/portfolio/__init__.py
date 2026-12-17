"""旧策略副本使用的导入名称。新策略从具体的仓位组件导入。"""

from strategies.blocks.portfolio.allocation.equal_slots import available_slots, allocated_weight


def decision_stages(direction, selection, management):
    return [
        {"label": "市场择时", "params": [
            "timing_model", "entry_threshold", "entry_floor", "ma_window", "amv_stop_mode",
            "amv_stop", "two_day_exit", "two_day_floor", "bias_limit", "opening_size",
        ]},
        {"label": "投资方向", "params": direction},
        {"label": "标的筛选", "params": selection},
        {"label": "持仓管理", "params": management},
    ]
