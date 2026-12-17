"""Resolve explicit strategy imports into a self-contained, dependency-ordered snapshot."""

from __future__ import annotations

import ast
from pathlib import Path


_PREFIX = "strategies.blocks."


def list_blocks(root: Path) -> list[str]:
    """List user-addressable components without importing them or running strategy code."""
    modules = []
    for path in root.rglob("*.py"):
        parts = path.relative_to(root).with_suffix("").parts
        if (path.stem != "__init__" and path.resolve() == path
                and all(part.isidentifier() and not part.startswith("_") for part in parts)):
            modules.append(".".join(parts))
    return sorted(modules)


def _block_file(root: Path, name: str) -> Path:
    path = root.joinpath(*name.split("."))
    path = path / "__init__.py" if path.is_dir() else path.with_suffix(".py")
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"Missing strategy block: {name}")
    return path


def _imports(source: str, owner: str) -> list[ast.ImportFrom]:
    tree = ast.parse(source, filename=owner)
    imports = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(item.name == "strategies.blocks" or item.name.startswith(_PREFIX) for item in node.names):
                raise ValueError(f"{owner}: use from strategies.blocks.<module> import <name>")
        elif isinstance(node, ast.ImportFrom):
            name = node.module or ""
            if name == "strategies" and any(item.name == "blocks" for item in node.names):
                raise ValueError(f"{owner}: import a specific strategy block")
            if name != "strategies.blocks" and not name.startswith(_PREFIX):
                continue
            if (node not in tree.body or node.level or name == "strategies.blocks"
                    or any(item.name == "*" for item in node.names)):
                raise ValueError(f"{owner}: use explicit top-level imports from a strategy block")
            imports.append(node)
    return imports


def bundle_source(
    source: str, root: Path, *, originals: dict[str, str] | None = None,
) -> str:
    """Resolve only imported files. A shared dependency is captured and evaluated once per load."""
    modules: dict[str, str] = {}
    stack: list[str] = []

    def resolve(name: str) -> None:
        if name in modules:
            return
        if name in stack:
            raise ValueError("Circular strategy block import: " + " -> ".join([*stack, name]))
        stack.append(name)
        raw = _block_file(root, name).read_text(encoding="utf-8")
        modules[name] = rewrite(raw, name)
        if originals is not None:
            originals[name] = raw
        stack.pop()

    def rewrite(raw: str, owner: str) -> str:
        if "strategies.blocks" not in raw:
            return raw
        nodes = _imports(raw, owner)
        if not nodes:
            return raw
        lines = raw.splitlines(keepends=True)
        for node in nodes:
            resolve(node.module.removeprefix(_PREFIX))
        for node in reversed(nodes):
            name = node.module.removeprefix(_PREFIX)
            names = ", ".join(item.asname or item.name for item in node.names)
            values = ", ".join(f"_qbw_blocks[{name!r}].{item.name}" for item in node.names)
            start, end = node.lineno - 1, node.end_lineno - 1
            prefix = lines[start].encode()[:node.col_offset].decode()
            suffix = lines[end].encode()[node.end_col_offset:].decode()
            if owner == "<strategy>" and node is nodes[0]:
                prefix += ("from app.strategy_runtime.loader import frozen_blocks as _qbw_load\n"
                           f"_qbw_blocks = _qbw_load({modules!r})\n")
            lines[start:end+1] = [f"{prefix}{names} = {values}{suffix}"]
        return "".join(lines)

    return rewrite(source, "<strategy>")
