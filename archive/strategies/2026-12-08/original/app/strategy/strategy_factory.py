"""把回测页「另存为策略」落成普通的 strategies/*.py 文件。

生成的文件继承 :class:`app.strategy.api.PresetStrategy`：它有源码、能在策略页
显示和编辑，回测时由入口整段执行 `base` 内置策略，而不是逐日 on_bar。
"""

from __future__ import annotations

import json
import re
import secrets
from dataclasses import fields, is_dataclass
from typing import Any, Dict, List

from app.strategy import loader
from app.strategy.registry import GLOBAL_PARAMETER_KEYS, get_strategy, has_strategy

_MAX_LABEL = 40
_MAX_UNIVERSE = 8000
# name 是策略实例的身份字段，不是可调参数；initial_cash 由回测表单统一注入。
_IGNORED_PARAMETER_KEYS = set(GLOBAL_PARAMETER_KEYS) | {"name"}


def _clean_label(label: str) -> str:
    text = str(label or "").strip()
    if not text:
        raise ValueError("策略名称不能为空")
    if len(text) > _MAX_LABEL:
        raise ValueError(f"策略名称最多 {_MAX_LABEL} 个字符")
    return text


def _clean_params(base: str, params: Dict[str, Any] | None) -> Dict[str, Any]:
    clean = {str(key): value for key, value in dict(params or {}).items() if str(key) not in _IGNORED_PARAMETER_KEYS}
    try:
        json.dumps(clean, ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"参数不是合法 JSON：{exc}") from exc
    # 让内置策略自己校验参数名与取值，错误信息原样返回给网页。
    spec = get_strategy(base, clean)
    # 把默认值也一并存进源码，策略页才有完整参数表；initial_cash 仍由表单全局注入。
    inner = getattr(spec, "strategy", None)
    if is_dataclass(inner):
        effective = {
            item.name: getattr(inner, item.name)
            for item in fields(inner)
            if item.name not in _IGNORED_PARAMETER_KEYS
        }
        try:
            json.dumps(effective, ensure_ascii=False)
        except (TypeError, ValueError):
            return clean
        return effective
    return clean


def _clean_universe(universe: List[str] | None) -> List[str]:
    items: List[str] = []
    for raw in universe or []:
        text = str(raw or "").strip()
        if not text:
            continue
        if len(text) > 64:
            raise ValueError(f"标的代码太长：{text[:20]}…")
        if text not in items:
            items.append(text)
    if len(items) > _MAX_UNIVERSE:
        raise ValueError(f"标的数量不能超过 {_MAX_UNIVERSE}")
    return items


def _new_key(base: str) -> str:
    stem = re.sub(r"[^a-z0-9]+", "_", str(base or "").lower()).strip("_") or "strategy"
    stem = stem[:24]
    for _ in range(20):
        key = f"{stem}_{secrets.token_hex(3)}"
        if not loader.source_path(key).exists():
            return key
    raise ValueError("生成策略名失败，请重试")


def _class_name(key: str) -> str:
    return "Preset_" + re.sub(r"[^0-9A-Za-z_]", "_", key)


def render_source(
    key: str,
    label: str,
    base: str,
    params: Dict[str, Any],
    universe: List[str],
    selection_source: Dict[str, str] | None = None,
) -> str:
    description = f"基于内置策略 {base} 的我的策略；可以改 base / params / universe，也可以改成普通 Strategy。"
    lines = [
        "# 由回测页「另存为策略」生成：内置策略的参数包装。",
        "# 保存后这里就是完整源码；改参数、换 base，或改成普通 Strategy 都可以。",
        "from app.strategy.api import PresetStrategy",
        "",
        "",
        f"class {_class_name(key)}(PresetStrategy):",
        f"    key = {key!r}",
        f"    label = {label!r}",
        f"    description = {description!r}",
        f"    base = {base!r}",
        f"    params = {params!r}",
        f"    universe = {universe!r}",
    ]
    if selection_source is not None:
        lines.append(f"    selection_source = {selection_source!r}")
    lines.append("")
    return "\n".join(lines)


def create_strategy(
    *,
    label: str,
    base: str,
    params: Dict[str, Any] | None = None,
    universe: List[str] | None = None,
    selection_source: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    name = str(base or "").strip()
    if not has_strategy(name):
        raise ValueError(f"基础策略不存在：{name}")
    clean_label = _clean_label(label)
    clean_params = _clean_params(name, params)
    clean_universe = _clean_universe(universe)
    clean_selection_source = loader.normalize_selection_source(selection_source)
    key = _new_key(name)
    source = render_source(key, clean_label, name, clean_params, clean_universe, clean_selection_source)
    info = loader.save_source(key, source)
    return info.to_dict()


__all__ = ["create_strategy", "render_source"]
