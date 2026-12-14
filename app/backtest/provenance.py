from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path, PurePosixPath
from typing import Any

import pandas as pd


_SHA256 = re.compile(r"[a-f0-9]{64}\Z", re.ASCII)
_SAFE_PATH_PART = re.compile(r"[A-Za-z0-9_.=-]+\Z", re.ASCII)
_FRAME_ALGORITHM = "sha256(pandas_hash_pandas_object_v1+schema)"


def frame_sha256(frame: pd.DataFrame | pd.Series) -> str:
    """Fingerprint the exact in-memory values passed to an execution engine."""
    digest = hashlib.sha256()
    if isinstance(frame, pd.DataFrame):
        schema = {
            "kind": "dataframe",
            "columns": [str(column) for column in frame.columns],
            "dtypes": [str(dtype) for dtype in frame.dtypes],
        }
    elif isinstance(frame, pd.Series):
        schema = {"kind": "series", "name": str(frame.name), "dtype": str(frame.dtype)}
    else:
        raise TypeError("Expected a pandas DataFrame or Series")
    digest.update(json.dumps(schema, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    values = pd.util.hash_pandas_object(frame, index=True, categorize=True).to_numpy(dtype="uint64")
    digest.update(values.tobytes())
    return digest.hexdigest()


def market_data_provenance(
    frames: dict[str, pd.DataFrame],
    scope: Any,
    *,
    data_scope: Any | None = None,
    price_source: str = "warehouse",
) -> dict[str, Any]:
    effective_scope = _scope_dict(data_scope if data_scope is not None else scope)
    inputs: list[dict[str, Any]] = []
    try:
        for asset_key in sorted(frames):
            frame = frames[asset_key]
            asset_type, separator, code = asset_key.partition(":")
            if not separator or not _SAFE_PATH_PART.fullmatch(asset_type) or not _SAFE_PATH_PART.fullmatch(code):
                raise ValueError("Market data identity is not a safe logical path")
            inputs.append(
                {
                    "role": "warehouse_price_frame",
                    "root": "data",
                    "path": f"effective-frame/{asset_type}/{code}",
                    "sha256": frame_sha256(frame),
                    "fingerprint": "effective_frame",
                }
            )
    except Exception:
        return unavailable_provenance(effective_scope, price_source, "data_fingerprint_unavailable")
    return {
        "schema_version": 1,
        "verification": "content" if inputs else "unavailable",
        "price_source": price_source,
        "inputs": inputs,
        "effective_scope": effective_scope,
        "fingerprint_algorithm": _FRAME_ALGORITHM,
        **({} if inputs else {"reason_codes": ["unverified_data_provenance"]}),
    }


def amv_data_provenance(
    event: dict[str, Any],
    scope: Any,
    *,
    data_dir: str | Path,
    amv_data_dir: str | Path,
) -> dict[str, Any]:
    effective_scope = _scope_dict(scope)
    price_source = event.get("price_source")
    if price_source not in {"reference", "warehouse"}:
        return unavailable_provenance(effective_scope, "unknown", "unverified_data_provenance")
    frames = event.get("frames")
    if not isinstance(frames, dict):
        return unavailable_provenance(effective_scope, price_source, "unverified_data_provenance")
    px = frames.get("px")
    amv = frames.get("amv")
    if not isinstance(px, pd.DataFrame) or not isinstance(amv, pd.Series):
        return unavailable_provenance(effective_scope, price_source, "unverified_data_provenance")

    inputs: list[dict[str, Any]] = []
    file_roles: set[str] = set()
    try:
        if price_source == "warehouse":
            selected_key = px.attrs.get("_qbw_selected_asset_key")
            selected_hash = px.attrs.get("_qbw_selected_raw_sha256")
            if not isinstance(selected_key, str) or not isinstance(selected_hash, str) or not _SHA256.fullmatch(selected_hash):
                raise ValueError("Warehouse selected input evidence is unavailable")
            asset_type, separator, code = selected_key.partition(":")
            if not separator or not _SAFE_PATH_PART.fullmatch(asset_type) or not _SAFE_PATH_PART.fullmatch(code):
                raise ValueError("Warehouse asset identity is not safe")
            inputs.append(
                {
                    "role": "warehouse_price_frame",
                    "root": "data",
                    "path": f"effective-frame/{asset_type}/{code}",
                    "sha256": selected_hash,
                    "fingerprint": "effective_frame",
                }
            )
        else:
            price_evidence = px.attrs.get("_qbw_input_evidence", [])
            for evidence in price_evidence:
                item = _public_file_input(evidence, data_dir=data_dir, amv_data_dir=amv_data_dir)
                inputs.append(item)
                file_roles.add(item["role"])
            if "reference_price" not in file_roles:
                raise ValueError("Reference price file evidence is missing")
        amv_evidence = amv.attrs.get("_qbw_input_evidence", [])
        for evidence in amv_evidence:
            item = _public_file_input(evidence, data_dir=data_dir, amv_data_dir=amv_data_dir)
            inputs.append(item)
            file_roles.add(item["role"])
        if not {"amv_values", "amv_calendar"} <= file_roles:
            raise ValueError("AMV values/calendar file evidence is missing")
        inputs.append(
            {
                "role": "amv_series_frame",
                "root": "amv_data",
                "path": "effective-frame/amv-series",
                "sha256": frame_sha256(amv),
                "fingerprint": "effective_frame",
            }
        )
        if price_source == "reference":
            inputs.append(
                {
                    "role": "reference_price_frame",
                    "root": "amv_data",
                    "path": "effective-frame/reference-price",
                    "sha256": frame_sha256(px),
                    "fingerprint": "effective_frame",
                }
            )
    except Exception:
        return unavailable_provenance(effective_scope, price_source, "unverified_data_provenance")
    return {
        "schema_version": 1,
        "verification": "content",
        "price_source": price_source,
        "inputs": inputs,
        "effective_scope": effective_scope,
        "fingerprint_algorithm": _FRAME_ALGORITHM,
    }


def unavailable_provenance(
    scope: dict[str, Any],
    price_source: str,
    reason: str,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "verification": "unavailable",
        "price_source": price_source,
        "inputs": [],
        "effective_scope": scope,
        "reason_codes": [reason],
    }


def stable_file_evidence(path: str | Path, *, role: str) -> dict[str, Any]:
    """Private loader evidence. The absolute path is removed before persistence."""
    file_path = Path(path)
    before = file_path.stat()
    digest_before = _file_sha256(file_path)
    after_read = file_path.stat()
    digest_after = _file_sha256(file_path)
    after = file_path.stat()
    stable = (
        _stat_identity(before) == _stat_identity(after_read) == _stat_identity(after)
        and digest_before == digest_after
    )
    return {
        "path": str(file_path),
        "role": role,
        "sha256": digest_before if stable else None,
        "size": int(before.st_size),
        "mtime_ns": int(before.st_mtime_ns),
        "stable": stable,
    }


def _public_file_input(
    evidence: Any,
    *,
    data_dir: str | Path,
    amv_data_dir: str | Path,
) -> dict[str, Any]:
    if not isinstance(evidence, dict) or evidence.get("stable") is not True:
        raise ValueError("Input file was not read stably")
    digest = evidence.get("sha256")
    if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
        raise ValueError("Input file digest is unavailable")
    path = Path(str(evidence.get("path", ""))).resolve(strict=True)
    roots = (
        # The unused warehouse namespace need not exist for a reference-only
        # AMV run.  The consumed evidence file above remains strict-resolved.
        ("data", Path(data_dir).resolve(strict=False)),
        ("amv_data", Path(amv_data_dir).resolve(strict=False)),
    )
    for root_name, root in roots:
        try:
            relative = path.relative_to(root)
        except ValueError:
            continue
        parts = relative.parts
        if not parts or any(part in {"", ".", ".."} or not _SAFE_PATH_PART.fullmatch(part) for part in parts):
            break
        role = evidence.get("role")
        if role not in {"reference_price", "amv_values", "amv_calendar", "warehouse_data"}:
            raise ValueError("Input file role is invalid")
        return {
            "role": role,
            "root": root_name,
            "path": PurePosixPath(*parts).as_posix(),
            "sha256": digest,
            "size": int(evidence["size"]),
            "mtime_ns": int(evidence["mtime_ns"]),
            "fingerprint": "file_content",
        }
    raise ValueError("Input file is outside an allowed logical root")


def _scope_dict(scope: Any) -> dict[str, Any]:
    if isinstance(scope, dict):
        return dict(scope)
    model_dump = getattr(scope, "model_dump", None)
    if callable(model_dump):
        return model_dump(mode="json")
    raise ValueError("Market scope is unavailable")


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _stat_identity(stat: Any) -> tuple[Any, ...]:
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
