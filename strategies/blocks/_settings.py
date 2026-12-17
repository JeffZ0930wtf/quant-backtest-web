"""参数由组件声明。完整策略只决定组合、显示顺序和有意覆盖的默认值。"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Controls:
    defaults: dict
    fields: dict
    visible_when: dict = field(default_factory=dict)


def compose(*, market=(), direction=(), selection=(), portfolio=()):
    defaults = {}
    ui = {"parameters": {}, "visible_when": {}, "stages": []}
    for label, groups in (("市场择时", market), ("标的池", direction),
                          ("标的筛选", selection), ("持仓管理", portfolio)):
        keys = []
        for group in groups:
            overlap = defaults.keys() & group.defaults.keys()
            if overlap:
                raise ValueError(f"Duplicate component parameters: {sorted(overlap)}")
            defaults.update(group.defaults)
            keys.extend(group.defaults)
            ui["parameters"].update(group.fields)
            ui["visible_when"].update(group.visible_when)
        if keys:
            ui["stages"].append({"label": label, "params": keys})
    return defaults, ui


def checked_params(params, defaults, retired, name):
    """在接入组件前检查策略允许的参数，保留退役参数的迁移提示。"""
    supplied = dict(params or {})
    obsolete = sorted(supplied.keys() & retired.keys())
    if obsolete:
        key = obsolete[0]
        raise ValueError(f"{key} is retired: {retired[key]}")
    unknown = sorted(supplied.keys() - defaults.keys())
    if unknown:
        raise ValueError(f"unsupported {name} parameters: {', '.join(unknown)}")
    return supplied
