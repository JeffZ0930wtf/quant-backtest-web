"""把 b1-gate 注册进策略仓库（幂等补丁，跑在服务器 ~/private/qbw 下）。"""

from __future__ import annotations

from pathlib import Path

REG = Path("app/strategy/registry.py")


def patch(text: str) -> str:
    if "b1_gate" in text:
        print("[skip] registry 已包含 b1-gate")
        return text

    anchor = "from app.strategy.base import StrategySpec, StrategyType\n"
    insert = (
        "from app.strategy.b1_gate import (\n"
        "    B1GateStrategy,\n"
        "    PARAMETER_DEFAULTS as B1_GATE_DEFAULTS,\n"
        "    configure_strategy as configure_b1_gate,\n"
        ")\n"
    )
    assert anchor in text, "找不到 base import 锚点"
    text = text.replace(anchor, insert + anchor, 1)
    print("[ok] import")

    anchor = '    "amv-scale": dict(SCALE_PARAMETER_DEFAULTS),\n'
    assert anchor in text, "找不到 STRATEGY_PARAMETER_DEFAULTS 锚点"
    text = text.replace(anchor, anchor + '    "b1-gate": dict(B1_GATE_DEFAULTS),\n', 1)
    print("[ok] defaults")

    anchor = (
        '        "amv-scale": StrategySpec(\n'
        '            name="amv-scale",\n'
        '            strategy=AmvScaleStrategy(),\n'
        '            strategy_type=StrategyType.CUSTOM,\n'
        '        ),\n'
    )
    assert anchor in text, "找不到 amv-scale spec 锚点"
    text = text.replace(
        anchor,
        anchor
        + '        "b1-gate": StrategySpec(\n'
        '            name="b1-gate",\n'
        '            strategy=B1GateStrategy(),\n'
        '            strategy_type=StrategyType.CUSTOM,\n'
        '        ),\n',
        1,
    )
    print("[ok] spec")

    anchor = (
        "        if isinstance(strategy, AmvScaleStrategy):\n"
        "            strategy = configure_scale_strategy(strategy, params)\n"
        "        else:\n"
        "            strategy = configure_strategy(strategy, params)\n"
    )
    assert anchor in text, "找不到 get_strategy 分派锚点"
    text = text.replace(
        anchor,
        "        if isinstance(strategy, AmvScaleStrategy):\n"
        "            strategy = configure_scale_strategy(strategy, params)\n"
        "        elif isinstance(strategy, B1GateStrategy):\n"
        "            strategy = configure_b1_gate(strategy, params)\n"
        "        else:\n"
        "            strategy = configure_strategy(strategy, params)\n",
        1,
    )
    print("[ok] dispatch")
    return text


def main() -> int:
    text = REG.read_text(encoding="utf-8")
    updated = patch(text)
    if updated != text:
        REG.write_text(updated, encoding="utf-8")
        print("registry.py 已更新")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
