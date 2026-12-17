from __future__ import annotations

import ast
import hashlib
import importlib.util
import inspect
import math
import os
import re
import sys
import tempfile
from pathlib import Path
from types import ModuleType
from typing import Any, Mapping

from app.backtest.strategy import DecisionStrategy
from app.strategy_runtime.authoring import ReviewRequest, SourceDraft
from app.strategy_runtime.block_sources import bundle_source, list_blocks


PROJECT_ROOT = Path(__file__).resolve().parents[2]
STRATEGY_DIR = PROJECT_ROOT / "strategies"
ALIASES = {
    "b1_gate_v5": "b1-gate-v5",
    "b1-gate-v5": "b1-gate-v5",
}
_RETIRED_KEYS = {
    "buy-and-hold",
    "ma5-cross",
    "amv-v5-portfolio",
    "amv_v5_portfolio_a27767",
    "amv-0amv",
    "amv-scale",
    "b1-gate",
}
_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
_SECRET_MODULE_PREFIXES = ("app.strategy.", "app.portfolio_engine.", "app.portfolio_rules.")


class StrategyNotFoundError(ValueError):
    """A named root strategy source does not exist."""


class StrategyRetiredError(StrategyNotFoundError):
    """A known legacy strategy name has been retired."""


class StrategySourceError(ValueError):
    """A root strategy source is invalid or cannot be loaded."""


def _validated_key(value: Any) -> str:
    if not isinstance(value, str) or not _KEY.fullmatch(value) or value in {".", ".."}:
        raise StrategyNotFoundError("Strategy key is invalid")
    return value


def _source_root(directory: str | os.PathLike[str] | None = None) -> Path:
    return (Path(directory) if directory is not None else STRATEGY_DIR).resolve()


def canonical_key(name: Any, *, directory: str | os.PathLike[str] | None = None) -> str:
    if not isinstance(name, str) or not name:
        raise StrategyNotFoundError("Unknown strategy")
    key = ALIASES.get(name, name)
    key = _validated_key(key)
    if not strategy_path(key, directory=directory).is_file():
        if name in _RETIRED_KEYS or key in _RETIRED_KEYS:
            raise StrategyRetiredError(f"Strategy is retired: {name}")
        raise StrategyNotFoundError(f"Strategy source not found: {name}")
    return key


def strategy_path(
    key: str,
    *,
    directory: str | os.PathLike[str] | None = None,
) -> Path:
    canonical = ALIASES.get(key, key)
    canonical = _validated_key(canonical)
    root = _source_root(directory)
    path = (root / f"{canonical}.py").resolve()
    if path.parent != root:
        raise StrategySourceError("Strategy source must be inside the active strategy directory")
    return path


def read_source(
    name: str,
    *,
    directory: str | os.PathLike[str] | None = None,
) -> str:
    key = canonical_key(name, directory=directory)
    try:
        return strategy_path(key, directory=directory).read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise StrategyNotFoundError(f"Strategy source not found: {key}") from exc


def available_blocks() -> list[str]:
    return list_blocks(PROJECT_ROOT / "strategies" / "blocks")


def prepare_review(
    strategy: SourceDraft, *, parameters: Mapping[str, object] | None = None,
    execution_assumptions: Mapping[str, object] | None = None,
) -> ReviewRequest:
    """Collect source text only. Never import, execute, transmit, or save a draft here."""
    if strategy.kind != "strategy":
        raise StrategySourceError("Review requires an assembled strategy")
    originals = {}
    _bundle(strategy.source, originals=originals)
    return ReviewRequest(
        strategy=strategy,
        components=tuple(SourceDraft("block", name, code) for name, code in originals.items()),
        parameters=dict(parameters or {}),
        execution_assumptions=dict(execution_assumptions or {}),
    )


def freeze_source(source: str) -> str:
    """Freeze transitive component sources while preserving editable strategy files."""
    return _bundle(source)


def _bundle(source: str, *, originals: dict[str, str] | None = None) -> str:
    try:
        return bundle_source(source, PROJECT_ROOT / "strategies" / "blocks", originals=originals)
    except (OSError, SyntaxError, ValueError) as exc:
        raise StrategySourceError(str(exc)) from exc


def frozen_blocks(sources: dict[str, str]) -> dict[str, ModuleType]:
    loaded = {}
    for name, code in sources.items():
        loaded[name] = _source_module(code, key=f"block_{name}", filename=f"<block:{name}>", blocks=loaded)
    return loaded


def frozen_exports(name: str, code: str, exports: list[str]) -> tuple[Any, ...]:
    # Existing run snapshots from the first four-file layout call this function directly.
    module = _source_module(code, key=f"block_{name}", filename=f"<block:{name}>")
    return tuple(getattr(module, member) for member in exports)


def _source_module(
    source: str, *, key: str, filename: str, blocks: dict[str, ModuleType] | None = None,
) -> ModuleType:
    if not isinstance(source, str) or not source.strip():
        raise StrategySourceError("Strategy source is empty")
    if blocks is None:
        source = freeze_source(source)
    if len(source.encode("utf-8")) > 1_000_000:
        raise StrategySourceError("Strategy source is too large")
    try:
        tree = ast.parse(source, filename=filename)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                modules = [node.module or ""]
            else:
                continue
            if any(name == prefix[:-1] or name.startswith(prefix) for name in modules for prefix in _SECRET_MODULE_PREFIXES):
                raise StrategySourceError("DecisionStrategy cannot import archived execution modules")
        code = compile(tree, filename, "exec")
    except StrategySourceError:
        raise
    except (SyntaxError, ValueError) as exc:
        raise StrategySourceError(str(exc)) from exc

    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    module_name = f"_qbw_active_strategy_{key.replace('-', '_')}_{digest[:20]}"
    module = ModuleType(module_name)
    module.__file__ = filename
    module.__package__ = ""
    if blocks is not None:
        module.__dict__["_qbw_blocks"] = blocks
    sys.modules[module_name] = module
    try:
        exec(code, module.__dict__)
    except Exception as exc:
        sys.modules.pop(module_name, None)
        raise StrategySourceError(f"Could not load {key}: {exc}") from exc
    return module


def _strategy_class(module: ModuleType, *, expected_key: str | None = None) -> type[DecisionStrategy]:
    candidates: list[type[DecisionStrategy]] = []
    for value in vars(module).values():
        if not inspect.isclass(value) or value is DecisionStrategy:
            continue
        try:
            is_strategy = issubclass(value, DecisionStrategy)
        except TypeError:
            continue
        if is_strategy and value.__module__ == module.__name__ and not inspect.isabstract(value):
            candidates.append(value)
    if len(candidates) != 1:
        raise StrategySourceError("A strategy source must define exactly one concrete DecisionStrategy")
    strategy_type = candidates[0]
    key = getattr(strategy_type, "key", None)
    if not isinstance(key, str) or not _KEY.fullmatch(key):
        raise StrategySourceError("DecisionStrategy.key must be a valid active source key")
    if expected_key is not None and key != expected_key:
        raise StrategySourceError(f"Source declares {key}, expected {expected_key}")
    if "execution_policy" in strategy_type.__dict__:
        raise StrategySourceError(
            "DecisionStrategy.execution_policy() is retired; move execution settings to the engine environment and declare books()"
        )
    if "run" in strategy_type.__dict__ or "run_backtest" in strategy_type.__dict__:
        raise StrategySourceError("DecisionStrategy sources must submit decisions through callbacks")
    return strategy_type


def validate_source(source: str, *, key: str | None = None) -> dict[str, Any]:
    expected = _validated_key(key) if key is not None else None
    probe_key = expected or "validation"
    module = _source_module(source, key=probe_key, filename=f"<{probe_key}>")
    strategy_type = _strategy_class(module, expected_key=expected)
    return _source_validation(strategy_type)


def _source_validation(strategy_type: type[DecisionStrategy]) -> dict[str, Any]:
    default_params = dict(getattr(strategy_type, "default_params", {}) or {})
    return {
        "valid": True,
        "key": str(strategy_type.key),
        "label": str(getattr(strategy_type, "label", strategy_type.key)),
        "default_params": default_params,
    }


def _direct_metadata_assignment(
    strategy_class: ast.ClassDef,
    attribute: str,
) -> tuple[ast.stmt, ast.expr]:
    assignments: list[tuple[ast.stmt, ast.expr | None]] = []
    for statement in strategy_class.body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            if isinstance(target, ast.Name) and target.id == attribute:
                assignments.append((statement, statement.value))
        elif isinstance(statement, ast.AnnAssign):
            target = statement.target
            if isinstance(target, ast.Name) and target.id == attribute:
                assignments.append((statement, statement.value))
    if len(assignments) != 1 or assignments[0][1] is None:
        raise StrategySourceError(f"Cannot uniquely locate DecisionStrategy.{attribute} assignment")
    statement, value = assignments[0]
    assert value is not None
    return statement, value


def _top_level_string_constant(tree: ast.Module, name: str) -> ast.Constant:
    assignments: list[ast.expr | None] = []
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            if isinstance(target, ast.Name) and target.id == name:
                assignments.append(statement.value)
        elif isinstance(statement, ast.AnnAssign):
            target = statement.target
            if isinstance(target, ast.Name) and target.id == name:
                assignments.append(statement.value)
    if (
        len(assignments) != 1
        or not isinstance(assignments[0], ast.Constant)
        or not isinstance(assignments[0].value, str)
    ):
        raise StrategySourceError(f"Cannot uniquely locate top-level string constant {name}")
    return assignments[0]


def _byte_span(source: str, node: ast.AST) -> tuple[int, int]:
    if (
        not hasattr(node, "lineno")
        or not hasattr(node, "col_offset")
        or not hasattr(node, "end_lineno")
        or not hasattr(node, "end_col_offset")
    ):
        raise StrategySourceError("Cannot locate strategy metadata value in source")
    line_starts = [0]
    for line in source.splitlines(keepends=True):
        line_starts.append(line_starts[-1] + len(line.encode("utf-8")))
    start = line_starts[node.lineno - 1] + node.col_offset
    end = line_starts[node.end_lineno - 1] + node.end_col_offset
    return start, end


def _metadata_source(
    source: str,
    *,
    class_name: str,
    updates: Mapping[str, Any],
) -> str:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as exc:
        raise StrategySourceError(str(exc)) from exc
    class_nodes = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name]
    if len(class_nodes) != 1:
        raise StrategySourceError("Cannot uniquely locate the strategy class in source")
    strategy_class = class_nodes[0]

    values: dict[str, tuple[ast.stmt, ast.expr]] = {
        attribute: _direct_metadata_assignment(strategy_class, attribute)
        for attribute in updates
    }
    edits: dict[tuple[int, int], bytes] = {}
    constant_edits: dict[str, tuple[ast.Constant, str]] = {}
    for attribute, replacement in updates.items():
        statement, value = values[attribute]
        if attribute == "default_params":
            start, end = _byte_span(source, value)
            edits[(start, end)] = repr(replacement).encode("utf-8")
            continue
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            start, end = _byte_span(source, value)
            edits[(start, end)] = repr(replacement).encode("utf-8")
            continue
        if not isinstance(value, ast.Name):
            raise StrategySourceError(f"Cannot locate literal DecisionStrategy.{attribute} value")

        constant = _top_level_string_constant(tree, value.id)
        references = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id == value.id
        ]
        metadata_references: dict[int, str] = {}
        for candidate_attribute, (_, candidate_value) in values.items():
            if (
                candidate_attribute in {"key", "label"}
                and candidate_attribute in updates
                and isinstance(candidate_value, ast.Name)
                and candidate_value.id == value.id
            ):
                metadata_references[id(candidate_value)] = updates[candidate_attribute]
        can_update_constant = (
            bool(references)
            and all(id(reference) in metadata_references for reference in references)
            and len(set(metadata_references.values())) == 1
        )
        if can_update_constant:
            constant_edits[value.id] = (constant, replacement)
        else:
            start, end = _byte_span(source, value)
            edits[(start, end)] = repr(replacement).encode("utf-8")

    for constant, replacement in constant_edits.values():
        start, end = _byte_span(source, constant)
        edits[(start, end)] = repr(replacement).encode("utf-8")

    source_bytes = source.encode("utf-8")
    for (start, end), replacement in sorted(edits.items(), reverse=True):
        source_bytes = source_bytes[:start] + replacement + source_bytes[end:]
    return source_bytes.decode("utf-8")


def _validate_persistable_value(value: Any, *, active: set[int] | None = None) -> None:
    if value is None or type(value) in {str, bool, int}:
        return
    if type(value) is float:
        if math.isfinite(value):
            return
        raise StrategySourceError("Strategy params must contain only finite persistable values")
    if type(value) is list:
        if active is None:
            active = set()
        if id(value) in active:
            raise StrategySourceError("Strategy params must contain only finite persistable values")
        active.add(id(value))
        for item in value:
            _validate_persistable_value(item, active=active)
        active.remove(id(value))
        return
    if type(value) is dict:
        if active is None:
            active = set()
        if id(value) in active:
            raise StrategySourceError("Strategy params must contain only finite persistable values")
        active.add(id(value))
        for key, item in value.items():
            if type(key) is not str:
                raise StrategySourceError("Strategy params must use string keys")
            _validate_persistable_value(item, active=active)
        active.remove(id(value))
        return
    raise StrategySourceError("Strategy params must contain only finite persistable values")


def validate_source_request(
    source: str,
    *,
    key: str | None = None,
    label: str | None = None,
    params: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    requested_key = _validated_key(key) if key is not None else None
    requested_label = label.strip() if label is not None else None
    if label is not None and not requested_label:
        raise StrategySourceError("Strategy label cannot be empty")
    if params is not None:
        if not isinstance(params, Mapping):
            raise StrategySourceError("Strategy params must be an object")
        if any(type(param_key) is not str for param_key in params):
            raise StrategySourceError("Strategy params must use string keys")
        original_instance = load_source(source, params)
        strategy_type = type(original_instance)
        original = _source_validation(strategy_type)
        effective_params = dict(original_instance.params)
        _validate_persistable_value(effective_params)
    else:
        probe_key = requested_key or "validation"
        module = _source_module(source, key=probe_key, filename=f"<{probe_key}>")
        strategy_type = _strategy_class(module)
        original = _source_validation(strategy_type)
        effective_params = None

    target_key = requested_key or original["key"]
    updates: dict[str, Any] = {}
    if requested_key is not None and requested_key != original["key"]:
        updates["key"] = requested_key
    if requested_label is not None and requested_label != original["label"]:
        updates["label"] = requested_label
    if effective_params is not None:
        updates["default_params"] = effective_params

    if not updates:
        return {**original, "source": source}

    final_source = _metadata_source(source, class_name=strategy_type.__name__, updates=updates)
    if effective_params is None:
        validation = validate_source(final_source, key=target_key)
    else:
        final_instance = load_source(final_source, {})
        validation = _source_validation(type(final_instance))
        if dict(final_instance.params) != effective_params or validation["default_params"] != effective_params:
            raise StrategySourceError("Materialized strategy params do not match the effective params")
    if validation["key"] != target_key or (requested_label is not None and validation["label"] != requested_label):
        raise StrategySourceError("Updated strategy metadata does not match the request")
    return {**validation, "source": final_source}


def load_source(
    source: str,
    params: Mapping[str, Any] | None = None,
    *,
    key: str | None = None,
) -> DecisionStrategy:
    if key is not None:
        expected_key = _validated_key(ALIASES.get(key, key))
    else:
        expected_key = None
    module = _source_module(source, key=expected_key or "inline", filename=f"<{expected_key or 'inline'}>")
    strategy_type = _strategy_class(module, expected_key=expected_key)
    supplied = dict(params or {})
    defaults = dict(getattr(strategy_type, "default_params", {}) or {})
    unsupported = set(supplied) - set(defaults)
    if unsupported:
        raise StrategySourceError(f"Unsupported strategy parameters: {', '.join(sorted(unsupported))}")
    try:
        return strategy_type(supplied)
    except Exception as exc:
        raise StrategySourceError(f"Could not initialize {strategy_type.key}: {exc}") from exc


def load_strategy(
    name: str,
    params: Mapping[str, Any] | None = None,
    *,
    directory: str | os.PathLike[str] | None = None,
) -> DecisionStrategy:
    key = canonical_key(name, directory=directory)
    return load_source(read_source(key, directory=directory), params, key=key)


def source_info(key: str, *, directory: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    canonical = canonical_key(key, directory=directory)
    source = read_source(canonical, directory=directory)
    validation = validate_source(source, key=canonical)
    path = strategy_path(canonical, directory=directory)
    source_root = _source_root(directory)
    display_root = source_root.parent if source_root.name == "strategies" else source_root
    strategy = load_strategy(canonical, directory=directory)
    requirements = strategy.requirements()
    books = strategy.books()
    if not isinstance(books, tuple):
        raise StrategySourceError("DecisionStrategy.books() must return a tuple of BookSpec values")
    return {
        "key": canonical,
        "name": canonical,
        "label": validation["label"],
        "description": str(getattr(strategy, "description", "")),
        "default_params": validation["default_params"],
        "parameters": validation["default_params"],
        "ui": dict(getattr(strategy, "ui", {}) or {}),
        "books": [{"book_id": book.book_id, "weight": book.weight} for book in books],
        "requirements": {
            "universe": str(getattr(requirements, "universe", "explicit")),
            "assets": [str(asset) for asset in getattr(requirements, "assets", ())],
        },
        "editable": True,
        "source_path": path.relative_to(display_root).as_posix(),
        "source_bytes": len(source.encode("utf-8")),
        "source_hash": hashlib.sha256(freeze_source(source).encode("utf-8")).hexdigest(),
    }


def save_source(
    key: str,
    source: str,
    *,
    directory: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    canonical = ALIASES.get(key, key)
    canonical = _validated_key(canonical)
    validate_source(source, key=canonical)
    path = strategy_path(canonical, directory=directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = source.encode("utf-8")
    descriptor, temporary = tempfile.mkstemp(prefix=f".{canonical}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
    return source_info(canonical, directory=directory)


def list_sources(*, directory: str | os.PathLike[str] | None = None) -> list[dict[str, Any]]:
    root = _source_root(directory)
    if not root.is_dir():
        return []
    keys = sorted(path.stem for path in root.glob("*.py") if _KEY.fullmatch(path.stem))
    return [source_info(key, directory=root) for key in keys]


def delete_source(name: str, *, directory: str | os.PathLike[str] | None = None) -> None:
    key = canonical_key(name, directory=directory)
    strategy_path(key, directory=directory).unlink()


__all__ = [
    "ALIASES",
    "StrategyNotFoundError",
    "StrategyRetiredError",
    "StrategySourceError",
    "canonical_key",
    "strategy_path",
    "read_source",
    "validate_source",
    "validate_source_request",
    "load_source",
    "load_strategy",
    "source_info",
    "save_source",
    "list_sources",
    "delete_source",
]

