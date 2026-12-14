"""Read-only access to previously saved daily signal records and ledger."""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import PROJECT_ROOT, Settings, get_settings

_SIGNAL_RUN_ID = re.compile(r"^sig_[0-9a-f]{32}$")
_SIGNAL_DATE = re.compile(r"^(?:\d{8}|\d{4}-\d{2}-\d{2})$")
_SIGNAL_READ_LOCK = threading.RLock()


@dataclass(frozen=True)
class SignalPaths:
    signal_dir: Path
    ledger_path: Path


def signal_paths(settings: Settings | None = None) -> SignalPaths:
    active = settings or get_settings()
    root = active.paths.result_dir
    if not root.is_absolute():
        root = PROJECT_ROOT / root
    return SignalPaths(signal_dir=root / "signals", ledger_path=root / "state" / "ledger.json")


def _read_json(path: Path) -> Any | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None


def read_ledger(settings: Settings | None = None) -> dict[str, Any]:
    value = _read_json(signal_paths(settings).ledger_path)
    if not isinstance(value, dict):
        return {"in_position": False, "entry_date": None, "entry_price": None, "note": ""}
    return value


def load_signal(as_of: str, settings: Settings | None = None) -> dict[str, Any] | None:
    if not isinstance(as_of, str) or not _SIGNAL_DATE.fullmatch(as_of):
        return None
    with _SIGNAL_READ_LOCK:
        value = _read_json(signal_paths(settings).signal_dir / f"{as_of}.json")
    return value if isinstance(value, dict) else None


def list_signals(limit: int = 40, settings: Settings | None = None) -> list[dict[str, Any]]:
    with _SIGNAL_READ_LOCK:
        value = _read_json(signal_paths(settings).signal_dir / "index.json")
    if not isinstance(value, list):
        return []
    entries = [item for item in value if isinstance(item, dict) and isinstance(item.get("as_of"), str)]
    entries.sort(key=lambda item: item["as_of"], reverse=True)
    return entries[: max(1, min(int(limit), 500))]


def latest_signal(settings: Settings | None = None) -> dict[str, Any] | None:
    entries = list_signals(limit=1, settings=settings)
    return load_signal(entries[0]["as_of"], settings=settings) if entries else None


def load_signal_run(signal_run_id: str, settings: Settings | None = None) -> dict[str, Any] | None:
    if not isinstance(signal_run_id, str) or not _SIGNAL_RUN_ID.fullmatch(signal_run_id):
        return None
    with _SIGNAL_READ_LOCK:
        value = _read_json(signal_paths(settings).signal_dir / "runs" / f"{signal_run_id}.json")
    if not isinstance(value, dict) or value.get("signal_run_id") != signal_run_id:
        return None
    return value
