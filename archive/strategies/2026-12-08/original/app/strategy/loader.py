"""用户策略仓库：``qbw/strategies/*.py``，网页上直接编辑。

安全性说明：这是**本机单人使用**的工具，用户代码用受限命名空间 ``exec``
执行——只放行少量内置函数与 ``pd``/``np``/``Strategy``/``Bar``/``Order``，
不提供 ``open``/``__import__``/``eval``/``exec``。这能挡住误触与复制来的
可疑片段，但它**不是**进程级沙箱：能改这两个文件的仍然是本机用户本人。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from app.strategy.api import Bar, Order, PresetStrategy, Strategy
from app.market.scope import AssetRef
from app.strategy.base import MarketScope

PROJECT_ROOT = Path(__file__).resolve().parents[2]
STRATEGY_DIR = PROJECT_ROOT / "strategies"

MAX_SOURCE_BYTES = 200_000
KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{1,39}$")
_SCREEN_PLAN_ID = re.compile(r"^sp_[0-9a-f]{32}$")
_SCREEN_REVISION = re.compile(r"^[0-9a-f]{64}$")
_SCREEN_ID = re.compile(r"^scr_[0-9a-f]{32}$")
_PROOF_SHA256 = re.compile(r"^[0-9a-f]{64}$")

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
    base: str = ""
    universe: List[str] = field(default_factory=list)
    selection_source: Dict[str, str] | None = None

    def to_dict(self) -> Dict[str, Any]:
        payload = {
            "key": self.key,
            "label": self.label or self.key,
            "description": self.description,
            "params": self.params,
            "updated_at": self.updated_at,
            "source_bytes": self.source_bytes,
            "error": self.error,
            "base": self.base,
            "universe": list(self.universe),
        }
        safe_source = normalize_selection_source(self.selection_source) if self.selection_source is not None else None
        if safe_source is not None:
            payload["selection_source"] = safe_source
        return payload


def normalize_selection_source(value: Any) -> Dict[str, str] | None:
    """Return only the narrow, fixed-pool provenance contract; reject all extra attributes."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"plan_id", "plan_revision", "as_of", "universe_mode"}:
        raise ValueError("selection_source must contain only fixed screen provenance fields")
    plan_id = value.get("plan_id")
    revision = value.get("plan_revision")
    as_of = value.get("as_of")
    universe_mode = value.get("universe_mode")
    if not isinstance(plan_id, str) or not _SCREEN_PLAN_ID.fullmatch(plan_id):
        raise ValueError("selection_source plan_id is invalid")
    if not isinstance(revision, str) or not _SCREEN_REVISION.fullmatch(revision):
        raise ValueError("selection_source plan_revision is invalid")
    if not isinstance(as_of, str) or not re.fullmatch(r"\d{8}", as_of):
        raise ValueError("selection_source as_of is invalid")
    try:
        datetime.strptime(as_of, "%Y%m%d")
    except ValueError as exc:
        raise ValueError("selection_source as_of is invalid") from exc
    if universe_mode != "fixed":
        raise ValueError("selection_source universe_mode must be fixed")
    return {
        "plan_id": plan_id,
        "plan_revision": revision,
        "as_of": as_of,
        "universe_mode": "fixed",
    }


def strategy_dir() -> Path:
    STRATEGY_DIR.mkdir(parents=True, exist_ok=True)
    return STRATEGY_DIR


def list_strategy_files(
    *, directory: str | Path | None = None, create_directory: bool = True
) -> List[Path]:
    if directory is None:
        root = strategy_dir() if create_directory else STRATEGY_DIR
    else:
        root = Path(directory)
        if create_directory:
            root.mkdir(parents=True, exist_ok=True)
    if not root.exists():
        return []
    return sorted(path for path in root.glob("*.py") if not path.name.startswith("_"))


def ensure_user_strategies(directory: str | Path | None = None) -> None:
    """首次运行时放一个模板，避免空列表。"""
    root = Path(directory) if directory is not None else strategy_dir()
    root.mkdir(parents=True, exist_ok=True)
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
        base=str(getattr(compiled, "base", "") or ""),
        universe=list(getattr(compiled, "universe", []) or []),
        selection_source=_verified_selection_source(STRATEGY_DIR, key, path.read_bytes(), compiled),
    )


def persist_selection_proof(
    key: str,
    *,
    screen_id: str,
    selection_source: Dict[str, Any],
    assets: List[Any],
) -> Dict[str, Any]:
    """Persist server-validated fixed-pool provenance outside editable strategy source."""
    validate_key(key)
    if not isinstance(screen_id, str) or not _SCREEN_ID.fullmatch(screen_id):
        raise ValueError("screen_id is invalid")
    safe_source = normalize_selection_source(selection_source)
    if safe_source is None:
        raise ValueError("selection_source is invalid")
    canonical_assets = _canonical_asset_keys(assets)

    root = strategy_dir()
    source_path_value = root / f"{key}.py"
    source_bytes = source_path_value.read_bytes()
    source_text = source_bytes.decode("utf-8")
    compiled = compile_strategy(source_text, key=key)
    compiled_source = _safe_selection_source(getattr(compiled, "selection_source", None))
    if compiled_source != safe_source:
        raise ValueError("strategy source provenance does not match verified selection")
    strategy_assets = _canonical_asset_keys(getattr(compiled, "universe", []) or [])
    if strategy_assets != canonical_assets:
        raise ValueError("strategy universe does not match verified selection")

    proof = {
        "schema_version": 1,
        "screen_id": screen_id,
        "selection_source": safe_source,
        "universe": canonical_assets,
        "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
    }
    proof_path = _selection_proof_path(root, key)
    content = json.dumps(proof, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
    _atomic_write_selection_proof(proof_path, content)

    for item in list_user_strategies(directory=root, create_template=False):
        if item.get("key") == key:
            return item
    raise ValueError("strategy could not be reloaded after provenance save")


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

    module_name = str(namespace.get("__name__") or "")
    classes = [
        value
        for value in namespace.values()
        if isinstance(value, type)
        and issubclass(value, Strategy)
        and value is not Strategy
        and getattr(value, "__module__", "") == module_name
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

    if isinstance(strategy, PresetStrategy):
        try:
            strategy.validate_base()
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "errors": [f"内置策略校验失败：{exc}"], "warnings": [], "preview": None}
        return {
            "ok": True,
            "errors": [],
            "warnings": ["这是内置策略的参数包装：运行时整段执行 base，未做合成行情预览。"],
            "preview": None,
        }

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


def list_user_strategies(
    *, directory: str | Path | None = None, create_template: bool = True
) -> List[Dict[str, Any]]:
    root = Path(directory) if directory is not None else STRATEGY_DIR
    if create_template:
        ensure_user_strategies(root)
    items: List[Dict[str, Any]] = []
    for path in list_strategy_files(directory=root, create_directory=False):
        key = path.stem
        source_bytes = path.read_bytes()
        text = source_bytes.decode("utf-8")
        error = ""
        label = key
        description = ""
        params: Dict[str, Any] = {}
        base = ""
        universe: List[str] = []
        selection_source: Dict[str, str] | None = None
        try:
            strategy = compile_strategy(text, key=key)
            label = getattr(strategy, "label", "") or key
            description = getattr(strategy, "description", "") or ""
            params = dict(getattr(strategy, "params", {}))
            base = str(getattr(strategy, "base", "") or "")
            universe = [str(item) for item in (getattr(strategy, "universe", []) or []) if str(item).strip()]
            selection_source = _verified_selection_source(root, key, source_bytes, strategy)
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
                base=base,
                universe=universe,
                selection_source=selection_source,
            ).to_dict()
        )
    return items


def _mtime_text(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")


def _safe_selection_source(value: Any) -> Dict[str, str] | None:
    try:
        return normalize_selection_source(value)
    except ValueError:
        return None


def _selection_proof_path(root: str | Path, key: str) -> Path:
    return Path(root) / ".qbw" / "selection_proofs" / f"{validate_key(key)}.json"


def _canonical_asset_keys(items: Any) -> List[str]:
    if not isinstance(items, (list, tuple)):
        raise ValueError("selection universe must be a list")
    keys: List[str] = []
    for item in items:
        asset = AssetRef.parse(item) if isinstance(item, str) else AssetRef.model_validate(item)
        keys.append(asset.key)
    return keys


def _verified_selection_source(
    root: str | Path,
    key: str,
    source_bytes: bytes,
    strategy: Strategy,
) -> Dict[str, str] | None:
    source = _safe_selection_source(getattr(strategy, "selection_source", None))
    if source is None:
        return None
    try:
        document = json.loads(_selection_proof_path(root, key).read_text(encoding="utf-8"))
        if not isinstance(document, dict) or set(document) != {
            "schema_version", "screen_id", "selection_source", "universe", "source_sha256"
        }:
            return None
        if document.get("schema_version") != 1:
            return None
        if not isinstance(document.get("screen_id"), str) or not _SCREEN_ID.fullmatch(document["screen_id"]):
            return None
        proof_source = normalize_selection_source(document.get("selection_source"))
        if proof_source != source:
            return None
        digest = document.get("source_sha256")
        if not isinstance(digest, str) or not _PROOF_SHA256.fullmatch(digest):
            return None
        if hashlib.sha256(source_bytes).hexdigest() != digest:
            return None
        proof_universe = document.get("universe")
        if not isinstance(proof_universe, list) or any(not isinstance(item, str) for item in proof_universe):
            return None
        canonical_proof = _canonical_asset_keys(proof_universe)
        if canonical_proof != proof_universe:
            return None
        current_universe = _canonical_asset_keys(getattr(strategy, "universe", []) or [])
        if current_universe != canonical_proof:
            return None
        return source
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError):
        return None


def _atomic_write_selection_proof(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary = handle.name
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass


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
