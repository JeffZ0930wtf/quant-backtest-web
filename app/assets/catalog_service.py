"""Atomic write path for the on-disk asset display catalog."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Mapping, Any

from app.assets import catalog as catalog_module
from app.assets.catalog import normalize_code
from app.data.inventory import invalidate_inventory

_CORE_FIELDS = frozenset({"name", "type", "pinyin", "initials"})
_IDENTITY_FIELDS = frozenset({"code", "ts_code", "asset_code", "asset_type"})


def upsert_asset_metadata(
    data_dir: str | Path,
    entries: Iterable[dict[str, Any]],
    *,
    replace: bool = False,
    sources: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Merge asset metadata without dropping benchmark or custom catalog entries.

    Explicit incoming fields win for the same asset. Unknown fields from the old
    entry remain unless the incoming entry explicitly supplies that field. In
    replace mode unmatched ordinary stock entries are removed, while benchmark,
    non-stock, and custom-extra entries are retained.
    """
    root = catalog_module._data_root(Path(data_dir))
    path = catalog_module._catalog_path(Path(data_dir))
    payload = _read_payload(path)
    existing = _normalize_existing_assets(payload.get("assets", {}))
    incoming = _normalize_incoming(entries)

    if replace:
        assets = {}
        preserved = 0
        for code, old_entry in existing.items():
            if code in incoming or not _preserve_unmatched(old_entry):
                continue
            assets[code] = old_entry
            preserved += 1
    else:
        assets = dict(existing)
        preserved = 0

    added = 0
    updated = 0
    for code, incoming_entry in incoming.items():
        old_entry = existing.get(code)
        merged = _with_defaults(_merge_entry(old_entry or {}, incoming_entry), code)
        assets[code] = merged
        if old_entry is None:
            added += 1
        elif merged != old_entry:
            updated += 1

    payload["assets"] = {code: assets[code] for code in sorted(assets)}
    payload["generated_at"] = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    if sources is not None:
        payload["sources"] = dict(sources)
    _atomic_write_json(path, payload)

    catalog_module.invalidate_catalog_cache(Path(data_dir))
    invalidate_inventory(root, [path])
    return {
        "assets": len(assets),
        "added": added,
        "updated": updated,
        "preserved": preserved,
        "replace": bool(replace),
    }


def _read_payload(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"assets": {}}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("asset catalog must be a JSON object")
    assets = payload.get("assets", {})
    if not isinstance(assets, dict):
        raise ValueError("asset catalog assets must be a JSON object")
    return payload


def _normalize_existing_assets(raw_assets: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    normalized: dict[str, dict[str, Any]] = {}
    rows = []
    for raw_code, raw_entry in raw_assets.items():
        code = normalize_code(str(raw_code))
        if not code:
            continue
        canonical = str(raw_code).strip().upper() == code
        rows.append((code, canonical, str(raw_code), raw_entry))
    for code, _canonical, _raw_code, raw_entry in sorted(rows, key=lambda row: (row[0], row[1], row[2])):
        if not isinstance(raw_entry, dict):
            raise ValueError(f"asset catalog entry for {code} must be a JSON object")
        fields = _normalize_fields(raw_entry)
        normalized[code] = _merge_entry(normalized.get(code, {}), fields)
    return {code: _with_defaults(entry, code) for code, entry in normalized.items()}


def _normalize_incoming(entries: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    normalized: dict[str, dict[str, Any]] = {}
    for raw_entry in entries:
        if not isinstance(raw_entry, dict):
            raise TypeError("asset metadata entries must be dictionaries")
        raw_code = raw_entry.get("code") or raw_entry.get("ts_code") or raw_entry.get("asset_code")
        code = normalize_code(str(raw_code or ""))
        if not code:
            raise ValueError("asset metadata entry must include a valid code")
        fields = _normalize_fields(raw_entry)
        normalized[code] = _merge_entry(normalized.get(code, {}), fields)
    return normalized


def _normalize_fields(raw: Mapping[str, Any]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for key, value in raw.items():
        if key in _IDENTITY_FIELDS:
            continue
        if key in _CORE_FIELDS:
            if value is None:
                continue
            normalized_value = str(value).strip()
            if key == "type":
                normalized_value = normalized_value.lower()
            fields[key] = normalized_value
        else:
            fields[key] = value
    if not fields.get("type"):
        asset_type = raw.get("asset_type")
        if asset_type is not None:
            fields["type"] = str(asset_type).strip().lower()
    return fields


def _merge_entry(
    old_entry: Mapping[str, Any],
    incoming_entry: Mapping[str, Any],
) -> dict[str, Any]:
    merged = dict(old_entry)
    for key, value in incoming_entry.items():
        if key in _CORE_FIELDS and (value is None or value == ""):
            continue
        merged[key] = value
    return merged


def _with_defaults(entry: Mapping[str, Any], code: str) -> dict[str, Any]:
    merged = dict(entry)
    if not merged.get("name"):
        merged["name"] = code
    if not merged.get("type"):
        merged["type"] = "stock"
    return merged


def _preserve_unmatched(entry: Mapping[str, Any]) -> bool:
    asset_type = str(entry.get("type", "stock")).lower()
    has_custom_fields = bool(set(entry) - _CORE_FIELDS)
    return asset_type in {"etf", "index"} or asset_type not in {"", "stock"} or has_custom_fields


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        descriptor, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        temp_path = Path(name)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, path)
    except Exception:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise
