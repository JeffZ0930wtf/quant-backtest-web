from __future__ import annotations

from dataclasses import replace
from typing import Any, Mapping

from app.strategy.amv import AmvStrategy, configure_strategy
from app.strategy.amv_portfolio import (
    AMV_PORTFOLIO_DEFAULTS,
    AmvV5PortfolioStrategy,
)
from app.strategy.amv_scale import (
    AmvScaleStrategy,
    SCALE_PARAMETER_DEFAULTS,
    configure_scale_strategy,
)
from app.strategy.b1_gate import (
    B1GateStrategy,
    PARAMETER_DEFAULTS as B1_GATE_DEFAULTS,
    PRESETS as B1_GATE_PRESETS,
    configure_strategy as configure_b1_gate,
)
from app.strategy.base import StrategySpec, StrategyType
from app.strategy.examples import BuyAndHoldStrategy, Ma5CrossStrategy

#: 回测表单统一维护的全局字段；不要再出现在策略参数里，否则 initial_cash 会有两份。
GLOBAL_PARAMETER_KEYS = frozenset({"initial_cash"})

#: Default parameters per strategy, exposed to the HTTP list endpoint so the
#: frontend can render an input for every knob. Keep JSON serializable.
STRATEGY_PARAMETER_DEFAULTS: dict[str, dict[str, Any]] = {
    "buy-and-hold": {"initial_cash": 1_000_000.0},
    "ma5-cross": {"ma_window": 5},
    "amv-0amv": AmvStrategy.parameter_defaults(),
    "amv-scale": dict(SCALE_PARAMETER_DEFAULTS),
    "amv-v5-portfolio": dict(AMV_PORTFOLIO_DEFAULTS),
    "b1-gate": dict(B1_GATE_DEFAULTS),
    "b1-gate-v5": {**B1_GATE_DEFAULTS, **B1_GATE_PRESETS["v5"]},
}


#: 枚举型参数在网页上渲染成下拉框；键名与参数名一致。
_REBALANCE_OPTIONS = [
    {"value": "none", "label": "不再平衡（买入后权重漂移）"},
    {"value": "daily", "label": "每日再平衡（收盘拉回目标）"},
]
_REBOUND_OPTIONS = [
    {"value": "amv", "label": "0AMV 当日上涨（默认）"},
    {"value": "price", "label": "收盘价高于前一日"},
]
_COST_MODEL_OPTIONS = [
    {"value": "real", "label": "真实费率（佣金 / 印花税 / 滑点）"},
    {"value": "flat", "label": "固定 bps"},
]
_AMV_EXIT_TIMING_OPTIONS = [
    {"value": "close", "label": "当日收盘价成交"},
    {"value": "open", "label": "次日开盘价成交"},
]
_AMV_EXIT_MODE_OPTIONS = [
    {"value": "full", "label": "全部清仓"},
    {"value": "trim", "label": "先减仓"},
]

_PARAMETER_OPTIONS: dict[str, dict[str, dict[str, Any]]] = {
    "amv-v5-portfolio": {"rebalance": {"options": _REBALANCE_OPTIONS}},
    "amv-scale": {"rebound": {"options": _REBOUND_OPTIONS}},
    "b1-gate": {
        "cost_model": {"options": _COST_MODEL_OPTIONS},
        "amv_exit_timing": {"options": _AMV_EXIT_TIMING_OPTIONS},
        "amv_exit_mode": {"options": _AMV_EXIT_MODE_OPTIONS},
    },
}

#: 参考价格序列代码（amv-0amv / amv-scale 的 price_code）→ 回测标的。
_AMV_PRICE_ASSETS: dict[str, str] = {
    "etf512100_qfq": "etf:512100.SH",
    "etf510300": "etf:510300.SH",
    "etf510500": "etf:510500.SH",
    "idx2000": "index:932000.CSI",
    "idx500": "index:000905.SH",
    "idx300": "index:000300.SH",
}

#: 前端渲染提示：标的由策略声明，回测页只在「策略设置」里渲染。
#:
#: mode=input   策略直接使用用户填的标的（buy-and-hold / ma5-cross / B1 / 用户策略）
#: mode=fixed   策略写死标的，页面只读展示 assets
#: mode=derived 策略按某个参数派生标的（v5 的 sleeves、AMV 的 price_code）
STRATEGY_UI: dict[str, dict[str, Any]] = {
    "buy-and-hold": {
        "universe": {
            "mode": "input",
            "default": "etf:512100.SH",
            "label": "标的",
            "hint": "该策略直接使用这里的标的；填 1 个即单标的，多个即等权组合。",
        },
    },
    "ma5-cross": {
        "universe": {
            "mode": "input",
            "default": "etf:512100.SH",
            "label": "标的",
            "hint": "该策略直接使用这里的标的；填 1 个即单标的，多个即等权组合。",
        },
    },
    "amv-0amv": {
        "universe": {
            "mode": "derived",
            "source": "price_code",
            "fallback": "etf:512100.SH",
            "assets": _AMV_PRICE_ASSETS,
            "label": "标的（由参数 price_code 派生）",
            "hint": "实际价格由参数 price_code 指定（默认 512100）；这里只读展示对应标的。",
        },
    },
    "amv-scale": {
        "universe": {
            "mode": "derived",
            "source": "price_code",
            "fallback": "etf:512100.SH",
            "assets": _AMV_PRICE_ASSETS,
            "label": "标的（由参数 price_code 派生）",
            "hint": "实际价格由参数 price_code 指定（默认 512100）；这里只读展示对应标的。",
        },
        "parameters": _PARAMETER_OPTIONS["amv-scale"],
    },
    "amv-v5-portfolio": {
        "universe": {
            "mode": "derived",
            "source": "sleeves",
            "fallback": "etf:512100.SH",
            "assets": {
                "idx2000": "index:932000.CSI",
                "idx500": "index:000905.SH",
                "idx300": "index:000300.SH",
                "etf512100_qfq": "etf:512100.SH",
                "etf510300": "etf:510300.SH",
                "etf510500": "etf:510500.SH",
            },
            "label": "标的（由参数 sleeves 派生）",
            "hint": "实际标的由参数 sleeves 决定；修改 sleeves 后会同步更新。",
        },
        "parameters": _PARAMETER_OPTIONS["amv-v5-portfolio"],
    },
    "b1-gate": {
        "universe": {
            "mode": "input",
            "default": "",
            "required": True,
            "label": "股票池（B1 名单从中选股）",
            "placeholder": "例如 600000.SH,000001.SZ；需覆盖 B1 名单",
            "hint": "B1 名单逐日变化；这里填候选股票池，回测会加载它们的日线，留空无法回测。",
        },
        "parameters": _PARAMETER_OPTIONS["b1-gate"],
    },
    "b1-gate-v5": {
        "universe": {
            "mode": "input",
            "default": "",
            "required": True,
            "label": "股票池（B1 名单从中选股）",
            "placeholder": "例如 600000.SH,000001.SZ；需覆盖 B1 名单",
            "hint": "B1 名单逐日变化；这里填候选股票池，回测会加载它们的日线，留空无法回测。",
        },
        "parameters": _PARAMETER_OPTIONS["b1-gate"],
    },
}


def _public_parameters(name: str) -> dict[str, Any]:
    """策略默认参数，去掉由回测表单统一维护的全局字段。"""
    defaults = STRATEGY_PARAMETER_DEFAULTS.get(name, {})
    return {key: value for key, value in defaults.items() if key not in GLOBAL_PARAMETER_KEYS}


def _build_strategies() -> dict[str, StrategySpec]:
    return {
        "buy-and-hold": StrategySpec(
            name="buy-and-hold",
            strategy=BuyAndHoldStrategy(),
            strategy_type=StrategyType.CUSTOM,
        ),
        "ma5-cross": StrategySpec(
            name="ma5-cross",
            strategy=Ma5CrossStrategy(),
            strategy_type=StrategyType.SIGNAL,
        ),
        "amv-0amv": StrategySpec(
            name="amv-0amv",
            strategy=AmvStrategy(),
            strategy_type=StrategyType.CUSTOM,
        ),
        "amv-scale": StrategySpec(
            name="amv-scale",
            strategy=AmvScaleStrategy(),
            strategy_type=StrategyType.CUSTOM,
        ),
        #: 固定权重多指数组合，共用同一个 0AMV 闸门（v5 含两日清仓）
        "amv-v5-portfolio": StrategySpec(
            name="amv-v5-portfolio",
            strategy=AmvV5PortfolioStrategy(),
            strategy_type=StrategyType.CUSTOM,
        ),
        "b1-gate": StrategySpec(
            name="b1-gate",
            strategy=B1GateStrategy(),
            strategy_type=StrategyType.CUSTOM,
        ),
        #: v5 = v4 + 「两日 ≤ −3.4% 且 当日 ≤ −1.5%」双条件出场
        "b1-gate-v5": StrategySpec(
            name="b1-gate-v5",
            strategy=configure_b1_gate(B1GateStrategy(), B1_GATE_PRESETS["v5"]),
            strategy_type=StrategyType.CUSTOM,
        ),
    }


def get_strategy(name: str, params: Mapping[str, Any] | None = None) -> StrategySpec:
    """Return the registered strategy; optional ``params`` override its defaults."""
    strategies = _build_strategies()
    try:
        spec = strategies[name]
    except KeyError as exc:
        msg = f"Unknown strategy: {name}"
        raise ValueError(msg) from exc
    if params:
        strategy = spec.strategy
        if isinstance(strategy, AmvScaleStrategy):
            strategy = configure_scale_strategy(strategy, params)
        elif isinstance(strategy, B1GateStrategy):
            strategy = configure_b1_gate(strategy, params)
        else:
            strategy = configure_strategy(strategy, params)
        spec = replace(spec, strategy=strategy)
    return spec


def has_strategy(name: str) -> bool:
    """Whether ``name`` is one of the built-in strategies (not a user file)."""
    return name in _build_strategies()


def get_strategy_parameters(name: str) -> dict[str, Any]:
    """Default parameters of one strategy (for GET /strategy or the run form)."""
    if name not in _build_strategies():
        msg = f"Unknown strategy: {name}"
        raise ValueError(msg)
    return _public_parameters(name)


def get_strategy_ui(name: str) -> dict[str, Any]:
    """UI metadata for one strategy (universe mode + parameter options)."""
    return dict(STRATEGY_UI.get(name) or {})


def list_strategies() -> list[dict[str, Any]]:
    """Catalog of registered strategies + default parameters + UI metadata."""
    items: list[dict[str, Any]] = []
    for name, spec in _build_strategies().items():
        item: dict[str, Any] = {
            "name": name,
            "strategy_type": spec.strategy_type.value,
            "parameters": _public_parameters(name),
        }
        ui = STRATEGY_UI.get(name)
        if ui:
            item["ui"] = ui
        items.append(item)
    return items
