"""对已通过入场条件的候选按当日种子抽样，或保留得分顺序。"""

import random

from strategies.blocks._settings import Controls


RANKING = Controls(
    defaults={
        "ranking": "random",
        "seed": 42,
    },
    fields={
        "ranking": {"label": "B1 名单选取方式", "type": "select", "options": [
            {"value": "random", "label": "随机抽取"}, {"value": "score", "label": "涨跌日均量比从高到低"}]},
        "seed": {"label": "候选抽样种子", "group": "仓位", "type": "integer", "step": 1, "description": "相同交易日和参数产生可复现的候选抽样。"},
    },
    visible_when={"seed": {"ranking": ["random"]}},
)


def pick_candidates(candidates, free, day, ranking, seed):
    if ranking == "score":
        return candidates[:free]
    rng = random.Random(f"{seed}:{day}")
    return rng.sample(candidates, k=min(free, len(candidates)))
