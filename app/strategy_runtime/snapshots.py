from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Mapping


_SECRET = re.compile(r"(?i)(token|secret|password|credential|authorization|api[_-]?key)")
_PRIVATE_PATH = re.compile(r"(?i)(path|file|directory|dir)$")


def _canonical_json(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _hash(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value)).hexdigest()


def _public_copy(value: Any, *, key: str = "") -> Any:
    if key and _SECRET.search(key):
        return "<redacted>"
    if isinstance(value, Mapping):
        return {
            str(name): _public_copy(item, key=str(name))
            for name, item in value.items()
            if not _SECRET.search(str(name))
        }
    if isinstance(value, (list, tuple)):
        return [_public_copy(item) for item in value]
    if value is None or type(value) in {str, bool, int}:
        if isinstance(value, str) and _PRIVATE_PATH.search(key):
            return "<protected path>"
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise ValueError("Snapshot metadata must contain finite JSON values")


def _write_once(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != content:
            raise OSError("Frozen snapshot content does not match its hash")
        return
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            if path.read_bytes() != content:
                raise OSError("Frozen snapshot content does not match its hash")
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def create_run_snapshot(
    *,
    key: str,
    source: str,
    params: Mapping[str, Any],
    scope: Mapping[str, Any],
    requirements: Mapping[str, Any],
    policy: Mapping[str, Any],
    data_provenance: Mapping[str, Any],
    artifact_dir: str | os.PathLike[str],
    initial_cash: float | None = None,
    request: Mapping[str, Any] | None = None,
    input_identities: Mapping[str, Any] | None = None,
    helper_identities: Mapping[str, Any] | None = None,
    engine_identity: str = "app.backtest.engine.BacktestEngine",
) -> dict[str, Any]:
    source_bytes = source.encode("utf-8")
    source_hash = hashlib.sha256(source_bytes).hexdigest()
    _write_once(Path(artifact_dir) / "sources" / f"{source_hash}.py", source_bytes)

    public_requirements = _public_copy(requirements)
    public_provenance = _public_copy(data_provenance)
    # Providers often supply the exact same collection in both fields. Redact once.
    if input_identities and data_provenance.get("input_identities") is input_identities:
        public_input_identities = public_provenance["input_identities"]
    else:
        public_input_identities = _public_copy(input_identities or {})
    public_helper_identities = _public_copy(helper_identities or {})
    public_policy = _public_copy(policy)
    public_params = _public_copy(params)
    public_scope = _public_copy(scope)
    public_request = _public_copy(request) if request is not None else None
    input_material = {
        "requirements": public_requirements,
        "provenance": public_provenance,
        "identities": public_input_identities,
        "helpers": public_helper_identities,
    }
    strategy = {
        "key": key,
        "source_hash": source_hash,
        "source_ref": f"sha256:{source_hash}",
        "params": public_params,
    }
    snapshot: dict[str, Any] = {
        "schema_version": 1,
        "strategy": strategy,
        "scope": public_scope,
        "inputs": {
            **input_material,
            "hash": _hash(input_material),
        },
        "policy": {
            "value": public_policy,
            "hash": _hash(public_policy),
        },
        "engine": {"identity": engine_identity},
    }
    if public_request is not None:
        if not isinstance(public_request, dict):
            raise ValueError("request snapshot must be a JSON object")
        snapshot["request"] = public_request
    if initial_cash is not None:
        if type(initial_cash) not in {int, float} or not math.isfinite(float(initial_cash)):
            raise ValueError("initial_cash must be finite")
        snapshot["capital"] = {"initial_cash": float(initial_cash)}
    snapshot["fingerprint"] = _hash(snapshot)
    return snapshot


__all__ = ["create_run_snapshot"]

