"""Pinned configuration binding for scheduled and manual AMV signal runs."""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.config import PROJECT_ROOT
from app.strategy.resolution import resolve_strategy_configuration
from app.strategy.versions import (
    ConfigurationValidationError,
    StrategyVersionStore,
)


_CONFIGURATION_ID = re.compile(r"^cfg_[0-9a-f]{32}$")
_REVISION = re.compile(r"^[0-9a-f]{64}$")
_BINDING_FIELDS = {"schema_version", "configuration_id", "revision", "updated_at"}


class SignalConfigurationStore:
    """Store the single immutable strategy revision used by future signal runs."""

    def __init__(
        self,
        result_dir: str | os.PathLike[str],
        *,
        version_store: StrategyVersionStore | None = None,
    ) -> None:
        root = Path(result_dir).expanduser()
        if not root.is_absolute():
            root = PROJECT_ROOT / root
        self.result_dir = root.absolute()
        self.path = self.result_dir / "state" / "signal-configuration.json"
        self.version_store = version_store or StrategyVersionStore()

    def get(self) -> dict[str, Any] | None:
        if not self.path.exists():
            return None
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            raise ConfigurationValidationError("Signal configuration binding is invalid") from None
        if not isinstance(value, dict) or set(value) != _BINDING_FIELDS:
            raise ConfigurationValidationError("Signal configuration binding is invalid")
        if (
            value.get("schema_version") != 1
            or type(value.get("schema_version")) is not int
            or not isinstance(value.get("configuration_id"), str)
            or not _CONFIGURATION_ID.fullmatch(value["configuration_id"])
            or not isinstance(value.get("revision"), str)
            or not _REVISION.fullmatch(value["revision"])
            or not isinstance(value.get("updated_at"), str)
            or len(value["updated_at"]) > 64
        ):
            raise ConfigurationValidationError("Signal configuration binding is invalid")
        try:
            datetime.fromisoformat(value["updated_at"])
        except ValueError:
            raise ConfigurationValidationError("Signal configuration binding is invalid") from None
        return {
            "schema_version": 1,
            "configuration_id": value["configuration_id"],
            "revision": value["revision"],
            "updated_at": value["updated_at"],
        }

    def save(self, configuration_id: str, revision: str | None = None) -> dict[str, Any]:
        if not isinstance(configuration_id, str) or not _CONFIGURATION_ID.fullmatch(configuration_id):
            raise ConfigurationValidationError("Signal configuration identifier is invalid")
        resolved = resolve_strategy_configuration(
            configuration_id,
            revision,
            store=self.version_store,
        )
        if resolved.capabilities.get("signal") is not True or resolved.signal_blockers:
            blocker = resolved.signal_blockers[0] if resolved.signal_blockers else None
            detail = blocker.get("message") if isinstance(blocker, dict) else None
            raise ConfigurationValidationError(
                str(detail or "Saved strategy configuration does not support daily signals")
            )

        binding = {
            "schema_version": 1,
            "configuration_id": resolved.configuration_id,
            "revision": resolved.revision,
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        _atomic_write(self.path, binding)
        return binding

    def clear(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            return


def _atomic_write(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temp_path = Path(temporary)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except Exception:
        try:
            temp_path.unlink()
        except OSError:
            pass
        raise
