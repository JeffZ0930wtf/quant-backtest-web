"""等权分配按持仓和待成交买单共同计算空位。"""

from strategies.blocks._settings import Controls


EQUAL_SLOTS = Controls(
    defaults={
        "max_positions": 3,
    },
    fields={
        "max_positions": {"label": "最大持仓数", "unit": "只", "group": "仓位", "type": "integer", "min": 1, "step": 1, "description": "同时持有的最大股票数量。"},
    },
)


def allocated_weight(market, normal_weight):
    return market.size * normal_weight


def available_slots(max_positions, positions, pending):
    occupied = set(positions) | set(pending)
    return occupied, max_positions - len(occupied)
