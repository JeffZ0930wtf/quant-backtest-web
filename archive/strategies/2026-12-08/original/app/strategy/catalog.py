"""Unified, safe strategy catalog for built-in, user, and portfolio rules."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from app.portfolio_rules.registry import get_portfolio_strategy, list_portfolio_strategies
from app.strategy import loader
from app.strategy.amv import (
    DEFAULT_AMV_PATH,
    DEFAULT_CALENDAR_PATH,
    DEFAULT_PRICE_CODE,
    load_amv_series,
    load_price_frame,
)
from app.strategy.api import PresetStrategy
from app.strategy.registry import (
    GLOBAL_PARAMETER_KEYS,
    get_strategy,
    get_strategy_parameters,
    get_strategy_ui,
    has_strategy,
    list_strategies,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
_LABEL_MAX = 80
_SECRET_KEY = re.compile(r"(?i)(token|secret|password|credential|authorization|api[_-]?key)")
_PRIVATE_PATH_KEY = re.compile(r"(?i)(path|file|directory|dir)$")
_SAFE_PRICE_CODE = re.compile(r"^[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)?$")
_GLOBAL_KEYS = set(GLOBAL_PARAMETER_KEYS) | {"name"}
_SIGNAL_AMV_PARAMETERS = {
    "price_code",
    "price_source",
    "entry_threshold",
    "entry_floor",
    "peak_stop",
    "ma_window",
    "amv_stop",
    "two_day_exit",
    "two_day_floor",
    "cost_bps",
    "amv_path",
    "calendar_path",
}
_SOURCE_MODULES = {
    "buy-and-hold": ("app/strategy/examples.py",),
    "ma5-cross": ("app/strategy/examples.py",),
    "amv-0amv": ("app/strategy/amv.py",),
    "amv-scale": ("app/strategy/amv_scale.py", "app/strategy/amv.py"),
    "amv-v5-portfolio": ("app/strategy/amv_portfolio.py", "app/strategy/amv.py"),
    "b1-gate": ("app/strategy/b1_gate.py", "app/strategy/amv.py"),
    "b1-gate-v5": ("app/strategy/b1_gate.py", "app/strategy/amv.py"),
}
_SHARED_FILES = (
    "app/backtest/unified.py",
    "app/backtest/engine.py",
    "app/backtest/models.py",
    "app/backtest/costs.py",
    "app/backtest/metrics.py",
    "app/strategy/api.py",
    "app/strategy/base.py",
    "app/strategy/loader.py",
    "app/strategy/registry.py",
    "app/market/scope.py",
    "app/market/history.py",
    "app/assets/normalization.py",
)
_FINGERPRINT_DIRS = (
    "app/data/storage",
    "app/screener",
    "app/factors",
    "app/indicators",
    "app/universe",
)


class UnknownStrategyError(ValueError):
    """Raised when a namespaced strategy identifier does not resolve."""


class InvalidStrategyConfiguration(ValueError):
    """Raised when a requested saved configuration cannot be normalized."""


@dataclass(frozen=True)
class StrategyDescriptor:
    id: str
    key: str
    label: str
    kind: str
    description: str
    parameters: dict[str, Any]
    universe: dict[str, Any]
    capabilities: dict[str, bool]
    engine: str
    source_fingerprint: str
    engine_fingerprint: str
    signal_blockers: list[dict[str, str]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "key": self.key,
            "label": _safe_display_text(self.label, fallback=self.key, limit=_LABEL_MAX),
            "kind": self.kind,
            "description": _safe_display_text(self.description, fallback="", limit=240),
            "parameters": _safe_parameters(self.parameters),
            "universe": _safe_universe_metadata(self.universe),
            "capabilities": dict(self.capabilities),
            "engine": self.engine,
            "source_fingerprint": self.source_fingerprint,
            "engine_fingerprint": self.engine_fingerprint,
            "signal_blockers": [dict(item) for item in self.signal_blockers],
        }


@dataclass(frozen=True)
class PreparedStrategyConfiguration:
    strategy_id: str
    key: str
    kind: str
    engine: str
    strategy_name: str
    label: str
    params: dict[str, Any]
    universe: list[str]
    universe_mode: str
    source: str | None
    base_strategy: str | None
    source_fingerprint: str
    engine_fingerprint: str
    capabilities: dict[str, bool]
    signal_blockers: list[dict[str, str]]


class StrategyCatalog:
    def __init__(self, *, strategy_dir: str | Path | None = None) -> None:
        self.strategy_dir = Path(strategy_dir) if strategy_dir is not None else Path(loader.STRATEGY_DIR)

    def list(self) -> list[StrategyDescriptor]:
        descriptors: list[StrategyDescriptor] = []
        for item in list_strategies():
            key = str(item["name"])
            descriptors.append(self._builtin_descriptor(key))
        for item in loader.list_user_strategies(directory=self.strategy_dir, create_template=False):
            descriptors.append(self._user_descriptor(str(item["key"]), item))
        for strategy in list_portfolio_strategies():
            descriptors.append(self._portfolio_descriptor(str(strategy.name)))
        kind_order = {"builtin": 0, "user": 1, "portfolio": 2}
        return sorted(descriptors, key=lambda item: (kind_order[item.kind], item.key))

    def get(self, strategy_id: str) -> StrategyDescriptor:
        kind, key = _split_strategy_id(strategy_id)
        if kind == "builtin" and has_strategy(key):
            return self._builtin_descriptor(key)
        if kind == "user" and loader.KEY_PATTERN.fullmatch(key):
            items = {
                str(item["key"]): item
                for item in loader.list_user_strategies(directory=self.strategy_dir, create_template=False)
            }
            if key in items:
                return self._user_descriptor(key, items[key])
        if kind == "portfolio":
            known = {str(item.name) for item in list_portfolio_strategies()}
            if key in known:
                return self._portfolio_descriptor(key)
        raise UnknownStrategyError("Unknown strategy identifier")

    def prepare(
        self,
        strategy_id: str,
        *,
        params: Mapping[str, Any] | None,
        universe: list[str] | None,
        label: str | None = None,
    ) -> PreparedStrategyConfiguration:
        descriptor = self.get(strategy_id)
        overrides = _validated_parameters(params)
        requested_universe = _validated_universe(universe)
        clean_label = _validate_label(label if label is not None else descriptor.label)

        if descriptor.kind == "builtin":
            return self._prepare_builtin(descriptor, overrides, requested_universe, clean_label)
        if descriptor.kind == "user":
            return self._prepare_user(descriptor, overrides, requested_universe, clean_label)
        return self._prepare_portfolio(descriptor, overrides, requested_universe, clean_label)

    def _builtin_descriptor(self, key: str) -> StrategyDescriptor:
        spec = get_strategy(key)
        source_fingerprint, engine_fingerprint = fingerprints_for(
            f"builtin:{key}",
            kind="builtin",
            engine="unified",
        )
        params = get_strategy_parameters(key)
        universe = get_strategy_ui(key).get("universe") or {"mode": "input"}
        signal, blockers = signal_capability(
            strategy_id=f"builtin:{key}",
            kind="builtin",
            params=params,
        )
        return StrategyDescriptor(
            id=f"builtin:{key}",
            key=key,
            label=str(getattr(spec.strategy, "label", "") or key),
            kind="builtin",
            description=str(getattr(spec.strategy, "description", "") or ""),
            parameters=params,
            universe=_universe_declaration(universe),
            capabilities={"backtest": True, "signal": signal, "edit_source": False},
            engine="unified",
            source_fingerprint=source_fingerprint,
            engine_fingerprint=engine_fingerprint,
            signal_blockers=blockers,
        )

    def _user_descriptor(self, key: str, info: Mapping[str, Any]) -> StrategyDescriptor:
        source_path = self.strategy_dir / f"{key}.py"
        if not source_path.is_file():
            raise UnknownStrategyError("Unknown strategy identifier")
        source = source_path.read_bytes()
        valid = not bool(info.get("error"))
        base = str(info.get("base") or "").strip()
        ui = get_strategy_ui(base).get("universe") if base and has_strategy(base) else None
        if not isinstance(ui, dict):
            ui = {"mode": "input"}
        source_fingerprint, engine_fingerprint = fingerprints_for(
            f"user:{key}",
            kind="user",
            engine="unified",
            source=source,
            base_strategy=base or None,
        )
        blockers = [] if valid else [_blocker("invalid_user_strategy", "策略源码无法解析，请在策略工作区查看或修复。")]
        if valid:
            blockers.append(_blocker("user_source_not_supported", "自定义用户源码暂不支持每日信号。"))
        params = info.get("params") if isinstance(info.get("params"), dict) else {}
        return StrategyDescriptor(
            id=f"user:{key}",
            key=key,
            label=str(info.get("label") or key),
            kind="user",
            description=str(info.get("description") or ""),
            parameters=params,
            universe=_universe_declaration(ui),
            capabilities={"backtest": valid, "signal": False, "edit_source": True},
            engine="unified",
            source_fingerprint=source_fingerprint,
            engine_fingerprint=engine_fingerprint,
            signal_blockers=blockers,
        )

    def _portfolio_descriptor(self, key: str) -> StrategyDescriptor:
        strategy = get_portfolio_strategy(key)
        definition = strategy.build()
        source_fingerprint, engine_fingerprint = fingerprints_for(
            f"portfolio:{key}",
            kind="portfolio",
            engine="portfolio_rule",
        )
        universe_data = definition.universe.model_dump(mode="json")
        universe = {
            "mode": "fixed",
            "read_only": True,
            "type": universe_data.get("type", "manual"),
            "codes": list(universe_data.get("codes") or []),
            "label": "组合规则固定股票池",
        }
        return StrategyDescriptor(
            id=f"portfolio:{key}",
            key=key,
            label=str(definition.display_name or key),
            kind="portfolio",
            description=str(definition.description or ""),
            parameters={},
            universe=universe,
            capabilities={"backtest": True, "signal": False, "edit_source": False},
            engine="portfolio_rule",
            source_fingerprint=source_fingerprint,
            engine_fingerprint=engine_fingerprint,
            signal_blockers=[_blocker("portfolio_rule_not_supported", "组合规则暂不支持每日信号。")],
        )

    def _prepare_builtin(
        self,
        descriptor: StrategyDescriptor,
        overrides: dict[str, Any],
        requested_universe: list[str],
        label: str,
    ) -> PreparedStrategyConfiguration:
        key = descriptor.key
        try:
            spec = get_strategy(key, overrides)
        except (TypeError, ValueError) as exc:
            raise InvalidStrategyConfiguration("Strategy parameters are invalid") from exc
        params = _effective_dataclass_parameters(spec.strategy)
        ui = get_strategy_ui(key).get("universe") or {"mode": "input"}
        universe_mode = _universe_mode(ui)
        derived_universe = _resolve_declared_universe(ui, params, key)
        effective_universe = _select_universe(
            universe_mode,
            requested_universe,
            derived_universe,
            ui,
            fallback=[],
        )
        source_fingerprint, engine_fingerprint = fingerprints_for(
            descriptor.id,
            kind="builtin",
            engine="unified",
        )
        signal, blockers = signal_capability(
            strategy_id=descriptor.id,
            kind="builtin",
            params=params,
        )
        return PreparedStrategyConfiguration(
            strategy_id=descriptor.id,
            key=key,
            kind="builtin",
            engine="unified",
            strategy_name=key,
            label=label,
            params=params,
            universe=effective_universe,
            universe_mode=universe_mode,
            source=None,
            base_strategy=None,
            source_fingerprint=source_fingerprint,
            engine_fingerprint=engine_fingerprint,
            capabilities={"backtest": True, "signal": signal, "edit_source": False},
            signal_blockers=blockers,
        )

    def _prepare_user(
        self,
        descriptor: StrategyDescriptor,
        overrides: dict[str, Any],
        requested_universe: list[str],
        label: str,
    ) -> PreparedStrategyConfiguration:
        source_path = self.strategy_dir / f"{descriptor.key}.py"
        if not source_path.is_file():
            raise UnknownStrategyError("Unknown strategy identifier")
        source_bytes = source_path.read_bytes()
        try:
            source = source_bytes.decode("utf-8")
            strategy = loader.compile_strategy(source, key=descriptor.key, params=overrides)
        except (UnicodeDecodeError, TypeError, ValueError) as exc:
            raise InvalidStrategyConfiguration("User strategy source or parameters are invalid") from exc
        if isinstance(strategy, PresetStrategy):
            try:
                strategy.validate_base()
                base_spec = get_strategy(strategy.base, dict(strategy.params))
            except (TypeError, ValueError) as exc:
                raise InvalidStrategyConfiguration("User strategy base or parameters are invalid") from exc
            params = _effective_dataclass_parameters(base_spec.strategy)
            base_strategy = strategy.base
            ui = get_strategy_ui(base_strategy).get("universe") or {"mode": "input"}
            wrapper_universe = list(strategy.universe)
        else:
            params = _validated_effective_parameters(dict(strategy.params))
            base_strategy = None
            ui = {"mode": "input"}
            wrapper_universe = []
        universe_mode = _universe_mode(ui)
        derived_universe = _resolve_declared_universe(ui, params, descriptor.key)
        effective_universe = _select_universe(
            universe_mode,
            requested_universe,
            derived_universe,
            ui,
            fallback=wrapper_universe,
        )
        source_fingerprint, engine_fingerprint = fingerprints_for(
            descriptor.id,
            kind="user",
            engine="unified",
            source=source_bytes,
            base_strategy=base_strategy,
        )
        return PreparedStrategyConfiguration(
            strategy_id=descriptor.id,
            key=descriptor.key,
            kind="user",
            engine="unified",
            strategy_name=descriptor.key,
            label=label,
            params=params,
            universe=effective_universe,
            universe_mode=universe_mode,
            source=source,
            base_strategy=base_strategy,
            source_fingerprint=source_fingerprint,
            engine_fingerprint=engine_fingerprint,
            capabilities={"backtest": True, "signal": False, "edit_source": True},
            signal_blockers=[_blocker("user_source_not_supported", "自定义用户源码暂不支持每日信号。")],
        )

    def _prepare_portfolio(
        self,
        descriptor: StrategyDescriptor,
        overrides: dict[str, Any],
        requested_universe: list[str],
        label: str,
    ) -> PreparedStrategyConfiguration:
        if overrides:
            raise InvalidStrategyConfiguration("Portfolio rules do not support parameter overrides")
        try:
            definition = get_portfolio_strategy(descriptor.key).build()
        except ValueError as exc:
            raise UnknownStrategyError("Unknown strategy identifier") from exc
        default_universe = _validated_universe([str(code) for code in definition.universe.codes])
        if requested_universe and requested_universe != default_universe:
            raise InvalidStrategyConfiguration("Portfolio rule universe is read-only")
        source_fingerprint, engine_fingerprint = fingerprints_for(
            descriptor.id,
            kind="portfolio",
            engine="portfolio_rule",
        )
        return PreparedStrategyConfiguration(
            strategy_id=descriptor.id,
            key=descriptor.key,
            kind="portfolio",
            engine="portfolio_rule",
            strategy_name=descriptor.key,
            label=label,
            params={},
            universe=default_universe,
            universe_mode="fixed",
            source=None,
            base_strategy=None,
            source_fingerprint=source_fingerprint,
            engine_fingerprint=engine_fingerprint,
            capabilities={"backtest": True, "signal": False, "edit_source": False},
            signal_blockers=[_blocker("portfolio_rule_not_supported", "组合规则暂不支持每日信号。")],
        )


def fingerprints_for(
    strategy_id: str,
    *,
    kind: str,
    engine: str,
    source: bytes | str | None = None,
    base_strategy: str | None = None,
) -> tuple[str, str]:
    if kind == "user":
        source_bytes = source.encode("utf-8") if isinstance(source, str) else bytes(source or b"")
        source_fingerprint = hashlib.sha256(source_bytes).hexdigest()
    elif kind == "portfolio":
        key = strategy_id.split(":", 1)[1]
        source_fingerprint = _fingerprint_files(_portfolio_source_files(key))
    else:
        key = strategy_id.split(":", 1)[1]
        source_fingerprint = _fingerprint_files(_builtin_source_files(key))
    return source_fingerprint, engine_fingerprint_for(engine, base_strategy=base_strategy)


def engine_fingerprint_for(engine: str, *, base_strategy: str | None = None) -> str:
    paths = list(_shared_engine_files())
    if engine == "portfolio_rule":
        paths.extend(_python_files("app/portfolio_engine"))
        paths.extend(
            _project_path(path)
            for path in (
                "app/data/preparation.py",
                "app/data/availability.py",
                "app/data/daily_basic.py",
                "app/data/providers/tushare_provider.py",
            )
        )
    if base_strategy:
        paths.extend(_builtin_source_files(base_strategy))
    return _fingerprint_files(paths)


def capabilities_for_revision(
    *,
    strategy_id: str,
    kind: str,
    params: Mapping[str, Any],
    engine: str,
    frozen_source_available: bool = True,
) -> tuple[dict[str, bool], list[dict[str, str]]]:
    if kind == "user":
        blockers = [] if frozen_source_available else [
            _blocker("frozen_source_missing", "已保存的用户源码版本不可用。")
        ]
        if frozen_source_available:
            blockers.append(_blocker("user_source_not_supported", "自定义用户源码暂不支持每日信号。"))
        return {
            "backtest": frozen_source_available,
            "signal": False,
            "edit_source": True,
        }, blockers
    if kind == "portfolio":
        return {
            "backtest": True,
            "signal": False,
            "edit_source": False,
        }, [_blocker("portfolio_rule_not_supported", "组合规则暂不支持每日信号。")]
    signal, blockers = signal_capability(strategy_id=strategy_id, kind=kind, params=params)
    return {"backtest": True, "signal": signal, "edit_source": False}, blockers


def signal_capability(
    *,
    strategy_id: str,
    kind: str,
    params: Mapping[str, Any],
) -> tuple[bool, list[dict[str, str]]]:
    if kind != "builtin" or strategy_id != "builtin:amv-0amv":
        code = "portfolio_rule_not_supported" if kind == "portfolio" else "strategy_not_supported"
        return False, [_blocker(code, "此策略类型暂不支持每日信号。")]

    blockers: list[dict[str, str]] = []
    unsupported = sorted(set(params) - _SIGNAL_AMV_PARAMETERS)
    if unsupported:
        blockers.append(
            _blocker(
                "unsupported_signal_parameters",
                "每日信号规则未覆盖此 AMV 参数组合。",
            )
        )
    price_source = str(params.get("price_source", "auto")).strip().lower()
    if price_source not in {"auto", "reference", "csv", "amv"}:
        blockers.append(_blocker("unsupported_price_source", "每日信号只读取 AMV 参考价格序列。"))
    for key, default in (("amv_path", DEFAULT_AMV_PATH), ("calendar_path", DEFAULT_CALENDAR_PATH)):
        if not _same_project_path(params.get(key, default), default):
            blockers.append(_blocker("unsupported_reference_inputs", "每日信号仅支持默认 AMV 序列和交易日历。"))
            break
    if float(params.get("two_day_exit", 0.0) or 0.0) != 0.0 or float(params.get("two_day_floor", 0.0) or 0.0) != 0.0:
        blockers.append(_blocker("unsupported_two_day_exit", "当前每日信号规则未实现双日出场参数。"))

    price_code = str(params.get("price_code", DEFAULT_PRICE_CODE))
    if not _SAFE_PRICE_CODE.fullmatch(price_code):
        blockers.append(_blocker("invalid_reference_price_code", "AMV 参考价格代码格式不受支持。"))
    elif price_source in {"auto", "reference", "csv", "amv"}:
        try:
            price = load_price_frame(price_code)
            amv = load_amv_series(DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH)
            required = {"open", "high", "low", "close"}
            usable = (
                price is not None
                and not price.empty
                and required.issubset(price.columns)
                and len(price) >= max(int(params.get("ma_window", 10)), 2)
                and amv is not None
                and not amv.empty
                and len(amv) >= max(int(params.get("ma_window", 10)), 2)
                and len(price.index.intersection(amv.index)) > 0
            )
            if not usable:
                blockers.append(_blocker("reference_data_unavailable", "AMV 参考价格或交易日历数据不可用。"))
        except Exception:  # noqa: BLE001 - readiness is a safe, read-only capability projection
            blockers.append(_blocker("reference_data_unavailable", "AMV 参考价格或交易日历数据不可用。"))
    return not blockers, blockers


def _builtin_source_files(key: str) -> list[Path]:
    modules = _SOURCE_MODULES.get(key)
    if modules is None:
        raise UnknownStrategyError("Unknown strategy identifier")
    paths = [_project_path("app/strategy/registry.py")]
    paths.extend(_project_path(path) for path in modules)
    return paths


def _portfolio_source_files(key: str) -> list[Path]:
    if key not in {str(item.name) for item in list_portfolio_strategies()}:
        raise UnknownStrategyError("Unknown strategy identifier")
    paths = [_project_path("app/portfolio_rules/registry.py")]
    paths.extend(_python_files("app/portfolio_rules"))
    return paths


def _shared_engine_files() -> list[Path]:
    paths = [_project_path(item) for item in _SHARED_FILES]
    for directory in _FINGERPRINT_DIRS:
        paths.extend(_python_files(directory))
    return paths


def _python_files(directory: str) -> list[Path]:
    path = _project_path(directory)
    return sorted(item for item in path.rglob("*.py") if "__pycache__" not in item.parts) if path.exists() else []


def _project_path(relative: str) -> Path:
    return PROJECT_ROOT / relative


def _fingerprint_files(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    unique = sorted({path.resolve(): path for path in paths}.values(), key=lambda item: item.as_posix())
    for path in unique:
        try:
            content = path.read_bytes()
        except OSError:
            content = b"<missing>"
        try:
            relative = path.resolve().relative_to(PROJECT_ROOT).as_posix()
        except ValueError:
            relative = path.name
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(content)
        digest.update(b"\0")
    return digest.hexdigest()


def _effective_dataclass_parameters(strategy: Any) -> dict[str, Any]:
    fields = getattr(strategy, "__dataclass_fields__", {})
    values = {
        name: getattr(strategy, name)
        for name in fields
        if name not in _GLOBAL_KEYS
    }
    return _validated_effective_parameters(values)


def _validated_parameters(params: Mapping[str, Any] | None) -> dict[str, Any]:
    if params is None:
        return {}
    if not isinstance(params, Mapping):
        raise InvalidStrategyConfiguration("Strategy parameters must be an object")
    values = dict(params)
    if any(not isinstance(key, str) for key in values):
        raise InvalidStrategyConfiguration("Strategy parameter names must be strings")
    if _contains_sensitive_key(values):
        raise InvalidStrategyConfiguration("Sensitive parameters cannot be saved")
    if _GLOBAL_KEYS.intersection(values):
        raise InvalidStrategyConfiguration("Global or identity parameters cannot be saved")
    safe_values = _json_safe_copy(values)
    if _contains_sensitive_value(safe_values):
        raise InvalidStrategyConfiguration("Sensitive parameters cannot be saved")
    return safe_values


def _validated_effective_parameters(params: Mapping[str, Any]) -> dict[str, Any]:
    values = dict(params)
    if _contains_sensitive_key(values):
        raise InvalidStrategyConfiguration("Sensitive parameters cannot be saved")
    if _GLOBAL_KEYS.intersection(values):
        values = {key: value for key, value in values.items() if key not in _GLOBAL_KEYS}
    values = _json_safe_copy(values)
    if _contains_sensitive_value(values):
        raise InvalidStrategyConfiguration("Sensitive parameters cannot be saved")
    return values


def _validated_universe(universe: list[str] | None) -> list[str]:
    if universe is None:
        return []
    if not isinstance(universe, list) or any(not isinstance(item, str) for item in universe):
        raise InvalidStrategyConfiguration("Strategy universe must be a list of strings")
    items: list[str] = []
    for raw in universe:
        item = raw.strip()
        if not item:
            continue
        if len(item) > 128:
            raise InvalidStrategyConfiguration("A strategy universe entry is too long")
        if _contains_sensitive_value(item):
            raise InvalidStrategyConfiguration("Sensitive universe values cannot be saved")
        if item not in items:
            items.append(item)
    if len(items) > 8000:
        raise InvalidStrategyConfiguration("Strategy universe is too large")
    return items


def _validate_label(label: Any) -> str:
    if not isinstance(label, str):
        raise InvalidStrategyConfiguration("Configuration label must be text")
    value = label.strip()
    if not value or len(value) > _LABEL_MAX:
        raise InvalidStrategyConfiguration("Configuration label must contain 1 to 80 characters")
    if _SECRET_KEY.search(value) or _contains_sensitive_value(value):
        raise InvalidStrategyConfiguration("Sensitive configuration metadata cannot be saved")
    return value


def _universe_declaration(value: Mapping[str, Any]) -> dict[str, Any]:
    result = dict(value)
    mode = _universe_mode(result)
    result["mode"] = mode
    if mode in {"fixed", "derived"}:
        result["read_only"] = True
    return _safe_universe_metadata(result)


def _safe_universe_metadata(value: Any) -> dict[str, Any]:
    result = _json_safe_copy(value, fallback={"mode": "input"})
    if _contains_sensitive_key(result) or _contains_sensitive_value(result):
        return {"mode": "input"}
    return _redact_private_paths(result)


def _universe_mode(ui: Mapping[str, Any]) -> str:
    mode = str(ui.get("mode") or "input").strip().lower()
    return mode if mode in {"input", "fixed", "derived"} else "input"


def _resolve_declared_universe(ui: Mapping[str, Any], params: Mapping[str, Any], strategy_name: str) -> list[str]:
    mode = _universe_mode(ui)
    if mode == "fixed":
        assets = ui.get("assets")
        if isinstance(assets, list):
            return [str(item).strip() for item in assets if str(item).strip()]
        raise InvalidStrategyConfiguration("Fixed strategy universe is invalid")
    if mode != "derived":
        return []
    source_name = str(ui.get("source") or "").strip()
    raw = params.get(source_name, "") if source_name else ""
    codes: list[str] = []
    if isinstance(raw, str):
        normalized = raw.replace("，", ",").replace("；", ";").replace(";", ",")
        codes = [part.split(":", 1)[0].strip().lower() for part in normalized.split(",") if part.strip()]
    elif isinstance(raw, (list, tuple)):
        codes = [str(item).strip().lower() for item in raw if str(item).strip()]
    assets_map = ui.get("assets") if isinstance(ui.get("assets"), dict) else {}
    resolved: list[str] = []
    for code in codes:
        asset = assets_map.get(code)
        if not isinstance(asset, str) or not asset:
            digits = code.split(".", 1)[0]
            if digits.isdigit():
                asset = assets_map.get(f"etf{digits}_qfq") or assets_map.get(digits)
        if isinstance(asset, str) and asset and asset not in resolved:
            resolved.append(asset)
    if resolved:
        return resolved
    fallback = ui.get("fallback")
    if isinstance(fallback, str) and fallback.strip():
        return [fallback.strip()]
    raise InvalidStrategyConfiguration(f"Derived universe is invalid for {strategy_name}")


def _select_universe(
    mode: str,
    requested: list[str],
    derived: list[str],
    ui: Mapping[str, Any],
    *,
    fallback: list[str],
) -> list[str]:
    if mode == "input":
        defaults: list[str] = []
        default = ui.get("default")
        if isinstance(default, str):
            defaults = [item.strip() for item in default.replace("，", ",").split(",") if item.strip()]
        chosen = requested or fallback or defaults
        if ui.get("required") and not chosen:
            raise InvalidStrategyConfiguration("This strategy requires a universe")
        return _validated_universe(chosen)
    if requested and requested != derived:
        raise InvalidStrategyConfiguration("This strategy universe is read-only")
    return _validated_universe(derived)


def _same_project_path(value: Any, expected: str) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        candidate = PROJECT_ROOT / candidate
    return candidate.resolve(strict=False) == Path(expected).expanduser().resolve(strict=False)


def _safe_parameters(value: Mapping[str, Any]) -> dict[str, Any]:
    try:
        result = _json_safe_copy(dict(value))
    except InvalidStrategyConfiguration:
        return {}
    if _contains_sensitive_key(result) or _contains_sensitive_value(result):
        return {}
    return _redact_private_paths(result)


def _contains_sensitive_key(value: Any) -> bool:
    if isinstance(value, Mapping):
        return any(
            _SECRET_KEY.search(str(key)) or _contains_sensitive_key(item)
            for key, item in value.items()
        )
    if isinstance(value, list):
        return any(_contains_sensitive_key(item) for item in value)
    return False


def _contains_sensitive_value(value: Any) -> bool:
    if isinstance(value, str):
        return bool(re.search(r"(?i)(?:bearer\s+\S+|(?:api[_-]?key|token|secret|password)\s*[:=]\s*\S+|sk-[A-Za-z0-9]{16,})", value))
    if isinstance(value, Mapping):
        return any(_contains_sensitive_value(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_sensitive_value(item) for item in value)
    return False


def _redact_private_paths(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            str(key): "<protected path>" if _PRIVATE_PATH_KEY.search(str(key)) and isinstance(item, str)
            else _redact_private_paths(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_private_paths(item) for item in value]
    return value


def _json_safe_copy(value: Any, fallback: Any = None) -> Any:
    try:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return json.loads(text)
    except (TypeError, ValueError, OverflowError) as exc:
        if fallback is not None:
            return fallback
        raise InvalidStrategyConfiguration("Configuration metadata must be finite JSON") from exc


def _safe_display_text(value: Any, *, fallback: str, limit: int) -> str:
    if not isinstance(value, str):
        return fallback
    text = value.strip()
    if not text or len(text) > limit or _SECRET_KEY.search(text) or _contains_sensitive_value(text):
        return fallback
    return text


def _split_strategy_id(strategy_id: Any) -> tuple[str, str]:
    if not isinstance(strategy_id, str) or ":" not in strategy_id:
        raise UnknownStrategyError("Unknown strategy identifier")
    kind, key = strategy_id.split(":", 1)
    if kind not in {"builtin", "user", "portfolio"} or not key or "/" in key or "\\" in key or ".." in key:
        raise UnknownStrategyError("Unknown strategy identifier")
    if any(ord(char) < 32 for char in key):
        raise UnknownStrategyError("Unknown strategy identifier")
    return kind, key


def _blocker(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}
