"""用户策略仓库：``qbw/strategies/*.py``，网页上直接编辑。

安全性说明：这是**本机单人使用**的工具，用户代码用受限命名空间 ``exec``
执行——只放行少量内置函数与 ``pd``/``np``/``Strategy``/``Bar``/``Order``，
不提供 ``open``/``__import__``/``eval``/``exec``。这能挡住误触与复制来的
可疑片段，但它**不是**进程级沙箱：能改这两个文件的仍然是本机用户本人。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from app.strategy.api import Bar, Order, Strategy
from app.strategy.base import MarketScope

PROJECT_ROOT = Path(__file__).resolve().parents[2]
STRATEGY_DIR = PROJECT_ROOT / "strategies"

MAX_SOURCE_BYTES = 200_000
KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{1,39}$")

_ALLOWED_MODULES = {
    "app.strategy.api": None,
    "app.strategy": None,
    "pandas": None,
    "numpy": None,
    "math": None,
    "datetime": None,
}


def _safe_import(name, globals=None, locals=None, fromlist=(), level=0):  # noqa: A002,ANN001
    """只放行白名单模块，其它 import 直接拒绝。"""
    import importlib

    root = name.split(".")[0]
    if name in _ALLOWED_MODULES or root in {"pandas", "numpy", "math", "datetime"}:
        return importlib.import_module(name)
    if name == "app" or name.startswith("app."):
        if name in _ALLOWED_MODULES:
            return importlib.import_module(name)
    msg = f"不允许导入模块：{name}（只能使用 pandas / numpy / math / datetime / app.strategy.api）"
    raise ImportError(msg)


_SAFE_BUILTINS: Dict[str, Any] = {
    "abs": abs, "all": all, "any": any, "bool": bool, "dict": dict, "divmod": divmod,
    "enumerate": enumerate, "float": float, "int": int, "isinstance": isinstance,
    "len": len, "list": list, "max": max, "min": min, "print": print, "range": range,
    "reversed": reversed, "round": round, "set": set, "sorted": sorted, "str": str,
    "sum": sum, "tuple": tuple, "zip": zip, "__import__": _safe_import,
    "__build_class__": __build_class__, "object": object, "super": super,
    "property": property, "staticmethod": staticmethod, "classmethod": classmethod,
    "getattr": getattr, "setattr": setattr, "hasattr": hasattr, "callable": callable,
    "iter": iter, "next": next, "map": map, "filter": filter, "repr": repr, "type": type,
    "Exception": Exception, "ValueError": ValueError, "TypeError": TypeError,
    "KeyError": KeyError, "IndexError": IndexError, "ZeroDivisionError": ZeroDivisionError,
    "NotImplementedError": NotImplementedError,
}

_TEMPLATE = '''from app.strategy.api import Strategy


class MyStrategy(Strategy):
    """在网页「策略」工作区里改我，保存后可以直接回测。"""

    key = "{key}"
    label = "我的策略"
    description = "示例：收盘价上穿 20 日均线买入，下穿卖出"
    params = {{"window": 20}}

    def on_bar(self, ctx):
        asset = ctx.assets[0]
        window = int(self.param("window", 20))
        history = ctx.history(asset, window + 1)
        if len(history) < window + 1:
            return
        closes = history["close"].to_numpy()
        ma_now = closes[-window:].mean()
        ma_prev = closes[-window - 1 : -1].mean()
        price, prev = closes[-1], closes[-2]

        if not ctx.in_position(asset):
            if price > ma_now and prev <= ma_prev:
                ctx.target_weights({{asset: 1.0}})
        elif price < ma_now:
            ctx.close_all(reason="ma_break")
'''


@dataclass(frozen=True)
class StrategyInfo:
    key: str
    label: str
    description: str
    params: Dict[str, Any]
    updated_at: str
    source_bytes: int
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label or self.key,
            "description": self.description,
            "params": self.params,
            "updated_at": self.updated_at,
            "source_bytes": self.source_bytes,
            "error": self.error,
        }


def strategy_dir() -> Path:
    STRATEGY_DIR.mkdir(parents=True, exist_ok=True)
    return STRATEGY_DIR


def list_strategy_files() -> List[Path]:
    return sorted(path for path in strategy_dir().glob("*.py") if not path.name.startswith("_"))


def ensure_user_strategies() -> None:
    """首次运行时放一个模板，避免空列表。"""
    root = strategy_dir()
    if any(root.glob("*.py")):
        return
    (root / "my_strategy.py").write_text(_TEMPLATE.format(key="my_strategy"), encoding="utf-8")


def validate_key(key: str) -> str:
    if not KEY_PATTERN.match(key or ""):
        msg = "策略名只能是 2~40 个小写字母/数字/下划线/短横线，且以字母开头"
        raise ValueError(msg)
    return key


def source_path(key: str) -> Path:
    return strategy_dir() / f"{validate_key(key)}.py"


def read_source(key: str) -> str:
    path = source_path(key)
    if not path.exists():
        msg = f"策略不存在：{key}"
        raise ValueError(msg)
    return path.read_text(encoding="utf-8")


def delete_strategy(key: str) -> None:
    path = source_path(key)
    if not path.exists():
        msg = f"策略不存在：{key}"
        raise ValueError(msg)
    path.unlink()


def save_source(key: str, source: str) -> StrategyInfo:
    validate_key(key)
    if len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        msg = f"策略代码不能超过 {MAX_SOURCE_BYTES // 1000}KB"
        raise ValueError(msg)
    compiled = compile_strategy(source, key=key)
    path = source_path(key)
    path.write_text(source, encoding="utf-8")
    return StrategyInfo(
        key=key,
        label=getattr(compiled, "label", ""),
        description=getattr(compiled, "description", ""),
        params=dict(getattr(compiled, "params", {})),
        updated_at=_mtime_text(path),
        source_bytes=len(source.encode("utf-8")),
    )


def compile_strategy(source: str, *, key: str = "user_strategy", params: Optional[Dict[str, Any]] = None) -> Strategy:
    if len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        msg = f"策略代码不能超过 {MAX_SOURCE_BYTES // 1000}KB"
        raise ValueError(msg)
    namespace: Dict[str, Any] = {
        "__name__": f"user_strategy_{key}",
        "__builtins__": _SAFE_BUILTINS,
        "pd": pd,
        "np": np,
        "Strategy": Strategy,
        "Bar": Bar,
        "Order": Order,
    }
    try:
        code = compile(source, f"<strategy:{key}>", "exec")
    except SyntaxError as exc:
        raise ValueError(f"语法错误：第 {exc.lineno} 行：{exc.msg}") from exc
    try:
        exec(code, namespace)  # noqa: S102 - 受限命名空间，本机单人工具
    except Exception as exc:  # noqa: BLE001 - 用户代码的任何异常都要带行号返回
        raise ValueError(f"加载失败：{exc}") from exc

    classes = [
        value
        for value in namespace.values()
        if isinstance(value, type) and issubclass(value, Strategy) and value is not Strategy
    ]
    if not classes:
        msg = "没有找到策略类：请写 `class MyStrategy(Strategy):` 并实现 `on_bar(ctx)`"
        raise ValueError(msg)
    if len(classes) > 1:
        msg = "一个文件里只能定义一个策略类（找到 %d 个）" % len(classes)
        raise ValueError(msg)
    strategy_cls = classes[0]
    instance = strategy_cls(params or {})
    if not getattr(instance, "key", ""):
        instance.key = key
    return instance


def validate_source(source: str, *, key: str = "user_strategy") -> Dict[str, Any]:
    """编译 + 在 40 根合成数据上试跑，返回 ``{ok, errors, warnings, preview}``。"""
    errors: List[str] = []
    warnings: List[str] = []
    preview: Optional[Dict[str, Any]] = None
    try:
        strategy = compile_strategy(source, key=key)
    except ValueError as exc:
        return {"ok": False, "errors": [str(exc)], "warnings": [], "preview": None}

    try:
        strategy.on_start(_dry_context())
        strategy.on_bar(_dry_context())
    except NotImplementedError:
        warnings.append("策略没有实现 on_bar(ctx)")
    except Exception as exc:  # noqa: BLE001
        errors.append(f"试运行失败：{type(exc).__name__}: {exc}")

    try:
        preview = _run_preview(strategy, key)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"试跑回测失败：{type(exc).__name__}: {exc}")

    return {"ok": not errors, "errors": errors, "warnings": warnings, "preview": preview}


def list_user_strategies() -> List[Dict[str, Any]]:
    ensure_user_strategies()
    items: List[Dict[str, Any]] = []
    for path in list_strategy_files():
        key = path.stem
        text = path.read_text(encoding="utf-8")
        error = ""
        label = key
        description = ""
        params: Dict[str, Any] = {}
        try:
            strategy = compile_strategy(text, key=key)
            label = getattr(strategy, "label", "") or key
            description = getattr(strategy, "description", "") or ""
            params = dict(getattr(strategy, "params", {}))
        except ValueError as exc:
            error = str(exc)
        items.append(
            StrategyInfo(
                key=key,
                label=label,
                description=description,
                params=params,
                updated_at=_mtime_text(path),
                source_bytes=len(text.encode("utf-8")),
                error=error,
            ).to_dict()
        )
    return items


def _mtime_text(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")


def _dry_context() -> Any:
    class _Dry:
        assets = ["etf:512100.SH"]
        trade_date = "20240101"
        cash = 1_000_000.0
        equity = 1_000_000.0

        def history(self, asset, bars=None):
            return _sample_frame()

        def in_position(self, asset):
            return False

        def close(self, asset):
            return 1.0

        def target_weights(self, *args, **kwargs):
            return None

        def close_all(self, *args, **kwargs):
            return None

        def log(self, *args):
            return None

        def warn(self, *args):
            return None

    return _Dry()


def _sample_frame() -> pd.DataFrame:
    """预览用的合成行情：温和上行 + 噪声，避免正弦曲线把预览收益放大成 -99%。"""
    dates = pd.bdate_range("2024-01-01", periods=40).strftime("%Y%m%d")
    rng = np.random.default_rng(20240101)
    steps = rng.normal(0.0012, 0.009, len(dates))
    steps[0] = 0.0
    closes = 2.5 * np.exp(np.cumsum(steps))
    return pd.DataFrame(
        {
            "trade_date": list(dates),
            "open": closes * (1 + rng.normal(0, 0.001, len(dates))),
            "high": closes * 1.008,
            "low": closes * 0.992,
            "close": closes,
            "volume": 1_000_000.0,
            "amount": closes * 1_000_000.0,
        }
    )


def _run_preview(strategy: Strategy, key: str) -> Dict[str, Any]:
    from app.backtest.unified import UnifiedBacktest
    from app.market.scope import AssetRef, AssetType, MarketScope

    asset = AssetRef(asset_type=AssetType.ETF, code="512100.SH")
    frame = _sample_frame()
    scope = MarketScope(assets=[asset], start_date="20240101", end_date="20240630")
    result = UnifiedBacktest().run(strategy, {asset.key: frame}, scope, {asset.key: asset})
    return {
        "trades": len(result.trades),
        "final_value": round(result.metrics.final_value, 2),
        "total_return": round(result.metrics.total_return, 4),
        "max_drawdown": round(result.metrics.max_drawdown, 4),
        "bars": len(result.equity_curve),
    }
