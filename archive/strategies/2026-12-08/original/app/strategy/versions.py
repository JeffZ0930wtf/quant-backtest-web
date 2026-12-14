"""Immutable, file-backed saved strategy configurations."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import tempfile
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from app.strategy import loader
from app.strategy.catalog import (
    PreparedStrategyConfiguration,
    StrategyCatalog,
    _safe_parameters,
    _validated_universe,
    capabilities_for_revision,
    fingerprints_for,
)

_CONFIGURATION_ID = re.compile(r"^cfg_[0-9a-f]{32}$")
_REVISION = re.compile(r"^[0-9a-f]{64}$")
_SOURCE_SNAPSHOT_ID = re.compile(r"^[0-9a-f]{64}$")
_SOURCE_COMPILE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_CONTENT_KEYS = (
    "schema_version",
    "strategy_id",
    "kind",
    "engine",
    "strategy_name",
    "label",
    "params",
    "universe",
    "universe_mode",
    "base_strategy",
    "source_fingerprint",
    "engine_fingerprint",
)


class ConfigurationNotFoundError(ValueError):
    """A configuration or revision identifier does not exist."""


class ConfigurationValidationError(ValueError):
    """Configuration input or stored metadata is invalid."""


class ConfigurationDriftError(ValueError):
    """The saved implementation fingerprints no longer match the current code."""

    def __init__(self, drift: list[dict[str, str]]) -> None:
        super().__init__("Saved strategy implementation has drifted")
        self.drift = [dict(item) for item in drift]


@dataclass(frozen=True)
class StrategyRevision:
    schema_version: int
    configuration_id: str
    revision: str
    strategy_id: str
    kind: str
    engine: str
    strategy_name: str
    label: str
    created_at: str
    params: dict[str, Any]
    universe: list[str]
    universe_mode: str
    base_strategy: str | None
    source_fingerprint: str
    engine_fingerprint: str
    capabilities: dict[str, bool]
    signal_blockers: list[dict[str, str]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "configuration_id": self.configuration_id,
            "revision": self.revision,
            "strategy_id": self.strategy_id,
            "kind": self.kind,
            "engine": self.engine,
            "strategy_name": self.strategy_name,
            "label": self.label,
            "created_at": self.created_at,
            "params": _safe_parameters(self.params),
            "universe": _validated_universe(self.universe),
            "universe_mode": self.universe_mode,
            "base_strategy": self.base_strategy,
            "source_fingerprint": self.source_fingerprint,
            "engine_fingerprint": self.engine_fingerprint,
            "capabilities": dict(self.capabilities),
            "signal_blockers": [dict(item) for item in self.signal_blockers],
        }


class StrategyVersionStore:
    def __init__(self, *, strategy_dir: str | Path | None = None) -> None:
        self.strategy_dir = Path(strategy_dir) if strategy_dir is not None else Path(loader.STRATEGY_DIR)
        self.versions_dir = self.strategy_dir / ".qbw" / "versions"

    def save(
        self,
        strategy_id: str,
        *,
        params: dict[str, Any],
        universe: list[str],
        label: str | None = None,
        configuration_id: str | None = None,
    ) -> StrategyRevision:
        if configuration_id is not None:
            config_id = self._validate_configuration_id(configuration_id)
            try:
                latest = self.get(config_id)
            except ConfigurationNotFoundError:
                raise
            if latest.strategy_id != strategy_id:
                raise ConfigurationValidationError("A configuration cannot change its strategy identity")
            effective_label = label if label is not None else latest.label
        else:
            config_id = self._new_configuration_id()
            effective_label = label

        try:
            prepared = StrategyCatalog(strategy_dir=self.strategy_dir).prepare(
                strategy_id,
                params=params,
                universe=universe,
                label=effective_label,
            )
        except ConfigurationNotFoundError:
            raise
        except ValueError as exc:
            from app.strategy.catalog import UnknownStrategyError

            if isinstance(exc, UnknownStrategyError):
                raise ConfigurationNotFoundError("Unknown strategy identifier") from None
            raise ConfigurationValidationError(str(exc)) from None
        except Exception:
            raise ConfigurationValidationError("Strategy configuration is invalid") from None

        content = self._content_from_prepared(prepared)
        revision_id = _content_hash(content)
        revision_path = self._revision_path(config_id, revision_id)
        source_path = self._source_path(config_id, revision_id) if prepared.source is not None else None
        latest_path = self._latest_path(config_id)
        revision_exists = revision_path.is_file()
        source_created = False
        revision_created = False

        try:
            if source_path is not None:
                if source_path.exists():
                    existing_source = source_path.read_bytes()
                    if existing_source != prepared.source.encode("utf-8"):
                        raise ConfigurationValidationError("Saved strategy source does not match its revision")
                elif revision_exists:
                    raise ConfigurationValidationError("Saved strategy source is unavailable")
                else:
                    _atomic_write(source_path, prepared.source)
                    source_created = True
            if revision_exists:
                saved = self._read_revision(config_id, revision_id)
                if _content_hash(self._content_from_revision(saved)) != revision_id:
                    raise ConfigurationValidationError("Saved strategy revision is invalid")
            else:
                record = {
                    **content,
                    "configuration_id": config_id,
                    "revision": revision_id,
                    "created_at": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
                }
                _atomic_write(revision_path, _canonical_json(record))
                revision_created = True
                saved = self._revision_from_record(record)
            _atomic_write(latest_path, _canonical_json({"schema_version": 1, "revision": revision_id}))
        except ConfigurationValidationError:
            if revision_created:
                _unlink_if_exists(revision_path)
            if source_created and source_path is not None:
                _unlink_if_exists(source_path)
            raise
        except Exception as exc:
            if revision_created:
                _unlink_if_exists(revision_path)
            if source_created and source_path is not None:
                _unlink_if_exists(source_path)
            raise ConfigurationValidationError("Unable to save strategy configuration") from None
        return self._decorate(saved)

    def get(self, configuration_id: str, revision: str | None = None) -> StrategyRevision:
        config_id = self._validate_configuration_id(configuration_id)
        if revision is None:
            latest_path = self._latest_path(config_id)
            if not latest_path.is_file():
                raise ConfigurationNotFoundError("Strategy configuration not found")
            try:
                latest = json.loads(latest_path.read_text(encoding="utf-8"))
                revision = latest.get("revision")
            except (OSError, json.JSONDecodeError, AttributeError):
                raise ConfigurationValidationError("Strategy configuration metadata is invalid") from None
        revision_id = self._validate_revision(revision)
        revision_path = self._revision_path(config_id, revision_id)
        if not revision_path.is_file():
            raise ConfigurationNotFoundError("Strategy configuration revision not found")
        return self._decorate(self._read_revision(config_id, revision_id))

    def list(self) -> list[dict[str, Any]]:
        versions_root = self._safe_versions_root()
        if not versions_root.is_dir():
            return []
        revisions: list[StrategyRevision] = []
        for directory in versions_root.iterdir():
            if not directory.is_dir() or not _CONFIGURATION_ID.fullmatch(directory.name):
                continue
            try:
                revisions.append(self.get(directory.name))
            except (ConfigurationNotFoundError, ConfigurationValidationError, OSError):
                continue
        revisions.sort(key=lambda item: (item.created_at, item.configuration_id), reverse=True)
        return [item.to_dict() for item in revisions]

    def list_versions(self, configuration_id: str) -> list[StrategyRevision]:
        config_id = self._validate_configuration_id(configuration_id)
        revisions_dir = self._revisions_dir(config_id)
        if not revisions_dir.is_dir():
            raise ConfigurationNotFoundError("Strategy configuration not found")
        revisions: list[StrategyRevision] = []
        for path in revisions_dir.glob("*.json"):
            if not _REVISION.fullmatch(path.stem):
                continue
            try:
                revisions.append(self.get(config_id, path.stem))
            except (ConfigurationNotFoundError, ConfigurationValidationError, OSError):
                continue
        revisions.sort(key=lambda item: (item.created_at, item.revision), reverse=True)
        return revisions

    def capture_source(self, source: str, *, key: str) -> dict[str, str]:
        """Store an immutable source snapshot addressed only by its content hash.

        key is the compile identity used to derive the same base-strategy
        dependency fingerprint as Task04; it is never used to construct a path.
        """
        if not isinstance(source, str) or not isinstance(key, str) or not _SOURCE_COMPILE_ID.fullmatch(key):
            raise ConfigurationValidationError("Source snapshot input is invalid")
        try:
            compiled = loader.compile_strategy(source, key=key)
            base_strategy = str(getattr(compiled, "base", "") or "").strip() or None
            source_fingerprint, engine_fingerprint = fingerprints_for(
                f"user:{key}",
                kind="user",
                engine="unified",
                source=source,
                base_strategy=base_strategy,
            )
        except Exception:
            raise ConfigurationValidationError("Source snapshot could not be fingerprinted") from None

        source_bytes = source.encode("utf-8")
        source_revision = hashlib.sha256(source_bytes).hexdigest()
        path = self._source_snapshot_path(source_revision)
        if path.exists():
            try:
                existing = path.read_bytes()
            except OSError:
                raise ConfigurationValidationError("Saved source snapshot is unavailable") from None
            if existing != source_bytes:
                raise ConfigurationValidationError("Saved source snapshot does not match its content ID")
        else:
            try:
                _atomic_write(path, source)
            except Exception:
                raise ConfigurationValidationError("Unable to save source snapshot") from None

        return {
            "source_revision": source_revision,
            "source_fingerprint": source_fingerprint,
            "engine_fingerprint": engine_fingerprint,
        }

    def read_source_snapshot(self, source_revision: str) -> str:
        revision = self._validate_source_snapshot_id(source_revision)
        path = self._source_snapshot_path(revision)
        try:
            source_bytes = path.read_bytes()
        except FileNotFoundError:
            raise ConfigurationNotFoundError("Source snapshot not found") from None
        except OSError:
            raise ConfigurationValidationError("Saved source snapshot is unavailable") from None
        if hashlib.sha256(source_bytes).hexdigest() != revision:
            raise ConfigurationValidationError("Saved source snapshot content is invalid")
        try:
            return source_bytes.decode("utf-8")
        except UnicodeDecodeError:
            raise ConfigurationValidationError("Saved source snapshot encoding is invalid") from None
    def read_source(self, configuration_id: str, revision: str) -> str:
        """Internal frozen-source read for the resolver; never include this in API output."""
        config_id = self._validate_configuration_id(configuration_id)
        revision_id = self._validate_revision(revision)
        saved = self._read_revision(config_id, revision_id)
        if saved.kind != "user":
            return ""
        path = self._source_path(config_id, revision_id)
        try:
            source_bytes = path.read_bytes()
        except OSError:
            raise ConfigurationValidationError("Saved strategy source is unavailable") from None
        if hashlib.sha256(source_bytes).hexdigest() != saved.source_fingerprint:
            raise ConfigurationValidationError("Saved strategy source is invalid")
        try:
            return source_bytes.decode("utf-8")
        except UnicodeDecodeError:
            raise ConfigurationValidationError("Saved strategy source is invalid") from None

    def _decorate(self, revision: StrategyRevision) -> StrategyRevision:
        source_available = True
        if revision.kind == "user":
            try:
                path = self._source_path(revision.configuration_id, revision.revision)
                source_available = (
                    path.is_file()
                    and hashlib.sha256(path.read_bytes()).hexdigest() == revision.source_fingerprint
                )
            except OSError:
                source_available = False
        capabilities, blockers = capabilities_for_revision(
            strategy_id=revision.strategy_id,
            kind=revision.kind,
            params=revision.params,
            engine=revision.engine,
            frozen_source_available=source_available,
        )
        return replace(revision, capabilities=capabilities, signal_blockers=blockers)

    def _content_from_prepared(self, prepared: PreparedStrategyConfiguration) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "strategy_id": prepared.strategy_id,
            "kind": prepared.kind,
            "engine": prepared.engine,
            "strategy_name": prepared.strategy_name,
            "label": prepared.label,
            "params": prepared.params,
            "universe": prepared.universe,
            "universe_mode": prepared.universe_mode,
            "base_strategy": prepared.base_strategy,
            "source_fingerprint": prepared.source_fingerprint,
            "engine_fingerprint": prepared.engine_fingerprint,
        }

    def _content_from_revision(self, revision: StrategyRevision) -> dict[str, Any]:
        return {
            "schema_version": revision.schema_version,
            "strategy_id": revision.strategy_id,
            "kind": revision.kind,
            "engine": revision.engine,
            "strategy_name": revision.strategy_name,
            "label": revision.label,
            "params": revision.params,
            "universe": revision.universe,
            "universe_mode": revision.universe_mode,
            "base_strategy": revision.base_strategy,
            "source_fingerprint": revision.source_fingerprint,
            "engine_fingerprint": revision.engine_fingerprint,
        }

    def _read_revision(self, configuration_id: str, revision: str) -> StrategyRevision:
        try:
            record = json.loads(self._revision_path(configuration_id, revision).read_text(encoding="utf-8"))
            if record.get("configuration_id") != configuration_id or record.get("revision") != revision:
                raise ConfigurationValidationError("Strategy configuration revision is invalid")
            content = {key: record[key] for key in _CONTENT_KEYS}
            if _content_hash(content) != revision:
                raise ConfigurationValidationError("Strategy configuration revision is invalid")
            return self._revision_from_record(record)
        except ConfigurationValidationError:
            raise
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
            raise ConfigurationValidationError("Strategy configuration metadata is invalid") from None

    def _revision_from_record(self, record: Mapping[str, Any]) -> StrategyRevision:
        try:
            params = json.loads(_canonical_json(record["params"]))
            universe = record["universe"]
            if not isinstance(universe, list) or any(not isinstance(item, str) for item in universe):
                raise ValueError
            if _validated_universe(universe) != universe:
                raise ValueError
            return StrategyRevision(
                schema_version=int(record["schema_version"]),
                configuration_id=str(record["configuration_id"]),
                revision=str(record["revision"]),
                strategy_id=str(record["strategy_id"]),
                kind=str(record["kind"]),
                engine=str(record["engine"]),
                strategy_name=str(record["strategy_name"]),
                label=str(record["label"]),
                created_at=str(record["created_at"]),
                params=params,
                universe=list(universe),
                universe_mode=str(record["universe_mode"]),
                base_strategy=str(record["base_strategy"]) if record.get("base_strategy") is not None else None,
                source_fingerprint=str(record["source_fingerprint"]),
                engine_fingerprint=str(record["engine_fingerprint"]),
                capabilities={},
                signal_blockers=[],
            )
        except (KeyError, TypeError, ValueError):
            raise ConfigurationValidationError("Strategy configuration metadata is invalid") from None

    def _new_configuration_id(self) -> str:
        for _ in range(20):
            candidate = f"cfg_{secrets.token_hex(16)}"
            if not self._configuration_dir(candidate).exists():
                return candidate
        raise ConfigurationValidationError("Unable to allocate a configuration identifier")

    def _validate_configuration_id(self, value: Any) -> str:
        if not isinstance(value, str) or not _CONFIGURATION_ID.fullmatch(value):
            raise ConfigurationNotFoundError("Strategy configuration not found")
        return value

    def _validate_revision(self, value: Any) -> str:
        if not isinstance(value, str) or not _REVISION.fullmatch(value):
            raise ConfigurationNotFoundError("Strategy configuration revision not found")
        return value

    def _safe_versions_root(self) -> Path:
        strategy_root = self.strategy_dir.resolve(strict=False)
        versions_root = self.versions_dir.resolve(strict=False)
        if not versions_root.is_relative_to(strategy_root):
            raise ConfigurationValidationError("Strategy version storage path is invalid")
        return versions_root

    def _safe_child(self, parent: Path, *parts: str) -> Path:
        root = parent.resolve(strict=False)
        candidate = parent.joinpath(*parts)
        if not candidate.resolve(strict=False).is_relative_to(root):
            raise ConfigurationNotFoundError("Strategy configuration not found")
        return candidate

    def _configuration_dir(self, configuration_id: str) -> Path:
        root = self._safe_versions_root()
        return self._safe_child(root, self._validate_configuration_id(configuration_id))

    def _revisions_dir(self, configuration_id: str) -> Path:
        return self._safe_child(self._configuration_dir(configuration_id), "revisions")

    def _revision_path(self, configuration_id: str, revision: str) -> Path:
        return self._safe_child(
            self._revisions_dir(configuration_id),
            f"{self._validate_revision(revision)}.json",
        )

    def _source_path(self, configuration_id: str, revision: str) -> Path:
        return self._safe_child(
            self._safe_child(self._configuration_dir(configuration_id), "sources"),
            f"{self._validate_revision(revision)}.py",
        )

    def _validate_source_snapshot_id(self, value: Any) -> str:
        if not isinstance(value, str) or not _SOURCE_SNAPSHOT_ID.fullmatch(value):
            raise ConfigurationNotFoundError("Source snapshot not found")
        return value

    def _source_snapshots_dir(self) -> Path:
        return self._safe_child(self._safe_versions_root(), "source-snapshots")

    def _source_snapshot_path(self, source_revision: str) -> Path:
        revision = self._validate_source_snapshot_id(source_revision)
        return self._safe_child(self._source_snapshots_dir(), f"{revision}.py")

    def _latest_path(self, configuration_id: str) -> Path:
        return self._safe_child(self._configuration_dir(configuration_id), "latest.json")


def _content_hash(content: Mapping[str, Any]) -> str:
    return hashlib.sha256(_canonical_json(content).encode("utf-8")).hexdigest()


def _canonical_json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError, OverflowError):
        raise ConfigurationValidationError("Configuration metadata must be finite JSON") from None


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        _unlink_if_exists(Path(temporary))


def _unlink_if_exists(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass
