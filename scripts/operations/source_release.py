"""Validate and transactionally switch a manifest-managed source snapshot."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any


_SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")
_PROTECTED_TOP_LEVEL = {".git", "data", "results", "logs", "strategies", "cache", "config", "db"}
_CONTROLLED_STRATEGY_PATHS = frozenset({
    # Keep the retired path accepted so existing before/rollback manifests remain usable.
    "strategies/amv_v5_portfolio_a27767.py",
    "strategies/0AMV_multidx.py",
    "strategies/b1_hold.py",
    "strategies/my_strategy.py",
    "strategies/b1-gate-v5.py",
})


class ReleaseError(Exception):
    """An expected refusal or safely reported release failure."""


@dataclass(frozen=True)
class ManifestFile:
    path: str
    sha256: str
    mode: int


@dataclass(frozen=True)
class Manifest:
    files: tuple[ManifestFile, ...]
    source_commit: str
    sha256: str


@dataclass(frozen=True)
class SwitchSummary:
    replaced: int
    added: int
    removed: int
    before_manifest_sha256: str
    after_manifest_sha256: str
    journal: str | None = None


@dataclass(frozen=True)
class RecoverySummary:
    restore: int
    remove_added: int
    before_manifest_sha256: str
    after_manifest_sha256: str
    journal: str


def _hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _is_template_path(parts: tuple[str, ...]) -> bool:
    if not parts:
        return False
    name = parts[-1].casefold()
    return ".example." in name or name.endswith(".example") or name.startswith("example.")


def _validate_manifest_path(raw_path: Any) -> str:
    if not isinstance(raw_path, str) or not raw_path:
        raise ReleaseError("manifest path must be a non-empty relative POSIX path")
    if "\\" in raw_path or "\x00" in raw_path:
        raise ReleaseError("manifest path must use POSIX separators")
    windows_path = PureWindowsPath(raw_path)
    if raw_path.startswith("/") or windows_path.is_absolute() or windows_path.drive:
        raise ReleaseError("absolute manifest paths are forbidden")
    parts = tuple(raw_path.split("/"))
    if any(part in {"", ".", ".."} for part in parts):
        raise ReleaseError("manifest path contains an unsafe component")
    if PurePosixPath(raw_path).as_posix() != raw_path:
        raise ReleaseError("manifest path is not canonical POSIX form")
    if any(any(char in part for char in '<>:"|?*') for part in parts):
        raise ReleaseError("manifest path contains a platform-reserved character")

    folded = tuple(part.casefold() for part in parts)
    if any(part == ".git" for part in folded):
        raise ReleaseError("protected path refused")
    if (
        folded[0] in {"db", "data", "results", "logs", "strategies", "cache"}
        and raw_path not in _CONTROLLED_STRATEGY_PATHS
        and not (
            parts[:2] == ("strategies", "blocks") and len(parts) >= 3
            and raw_path.endswith(".py") and parts[-1][:-3].isidentifier()
            and all(part.isidentifier() for part in parts[2:-1])
        )
    ):
        raise ReleaseError("protected path refused")
    if folded[0] == "config" and not _is_template_path(parts):
        raise ReleaseError("protected path refused")
    if folded[0] == ".env" or folded[0].startswith(".env."):
        if raw_path != ".env.example":
            raise ReleaseError("protected path refused")
    if len(folded) >= 2 and folded[0] == "amv_bt":
        if folded[1] == "data" or (folded[1] == ".ts_token"):
            raise ReleaseError("protected path refused")
        if len(folded) == 2 and folded[1] == "ts_probe.py":
            raise ReleaseError("protected path refused")
    return raw_path


def _read_manifest(manifest_path: str | os.PathLike[str]) -> Manifest:
    try:
        raw = Path(manifest_path).read_bytes()
    except OSError as exc:
        raise ReleaseError("manifest could not be read") from exc
    try:
        document = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ReleaseError("manifest is not valid UTF-8 JSON") from exc
    if not isinstance(document, dict) or set(document) != {"version", "files", "source_commit"}:
        raise ReleaseError("manifest must contain version, files, and source_commit")
    if type(document["version"]) is not int or document["version"] != 1:
        raise ReleaseError("unsupported manifest version")
    if not isinstance(document["source_commit"], str):
        raise ReleaseError("source_commit must be a string")
    if not isinstance(document["files"], list):
        raise ReleaseError("manifest files must be a list")

    entries: list[ManifestFile] = []
    seen: set[str] = set()
    for item in document["files"]:
        if not isinstance(item, dict) or set(item) != {"path", "sha256", "mode"}:
            raise ReleaseError("manifest file entries must contain path, sha256, and mode")
        rel_path = _validate_manifest_path(item["path"])
        folded_path = rel_path.casefold()
        if folded_path in seen:
            raise ReleaseError("duplicate manifest path")
        seen.add(folded_path)
        digest = item["sha256"]
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            raise ReleaseError("manifest sha256 must contain 64 hexadecimal characters")
        mode = item["mode"]
        if type(mode) is not int or mode < 0 or mode > 0o777:
            raise ReleaseError("manifest mode must be an integer permission mode")
        entries.append(ManifestFile(rel_path, digest.lower(), mode))

    for entry in entries:
        components = entry.path.split("/")
        for index in range(1, len(components)):
            if "/".join(components[:index]).casefold() in seen:
                raise ReleaseError("manifest paths cannot contain file and directory conflicts")
    return Manifest(tuple(entries), document["source_commit"], _hash_bytes(raw))


def _resolve_root(root_arg: str | os.PathLike[str]) -> Path:
    root_path = Path(root_arg).expanduser().absolute()
    if root_path.is_symlink():
        raise ReleaseError("root cannot be a symbolic link")
    try:
        root = root_path.resolve(strict=True)
    except OSError as exc:
        raise ReleaseError("root is unavailable") from exc
    if not root.is_dir():
        raise ReleaseError("root must be a directory")
    return root


def _managed_path(root: Path, rel_path: str) -> Path:
    path = root
    components = rel_path.split("/")
    try:
        for index, component in enumerate(components):
            path = path / component
            if path.is_symlink():
                raise ReleaseError("symbolic links are forbidden in managed paths")
            if index < len(components) - 1 and path.exists() and not path.is_dir():
                raise ReleaseError("managed path parent is not a directory")
            resolved = path.resolve(strict=False)
            if not resolved.is_relative_to(root):
                raise ReleaseError("managed path escapes root")
    except OSError as exc:
        raise ReleaseError("managed path could not be resolved") from exc
    return path


def _validate_current(root: Path, manifest: Manifest) -> None:
    for entry in manifest.files:
        path = _managed_path(root, entry.path)
        if not path.exists() or not path.is_file():
            raise ReleaseError("current manifest file is missing or not a regular file")
        try:
            actual = _hash_file(path)
        except OSError as exc:
            raise ReleaseError("current source file could not be read") from exc
        if actual != entry.sha256:
            raise ReleaseError("current source hash mismatch")


def _validate_package(package_path: str | os.PathLike[str], manifest: Manifest) -> dict[str, bytes]:
    expected = {entry.path: entry for entry in manifest.files}
    found: dict[str, bytes] = {}
    try:
        with tarfile.open(package_path, mode="r:gz") as archive:
            members = archive.getmembers()
            for member in members:
                rel_path = _validate_manifest_path(member.name)
                if rel_path != member.name:
                    raise ReleaseError("package member path is not canonical")
                if not member.isfile():
                    raise ReleaseError("package may contain regular files only")
                if rel_path in found:
                    raise ReleaseError("duplicate package member")
                if rel_path not in expected:
                    raise ReleaseError("package member set does not match target manifest")
                if member.size < 0:
                    raise ReleaseError("package member has an invalid size")
                stream = archive.extractfile(member)
                if stream is None:
                    raise ReleaseError("package member could not be read")
                with stream:
                    data = stream.read()
                if len(data) != member.size or _hash_bytes(data) != expected[rel_path].sha256:
                    raise ReleaseError("target package hash mismatch")
                found[rel_path] = data
    except ReleaseError:
        raise
    except (OSError, tarfile.TarError, EOFError) as exc:
        raise ReleaseError("target package could not be validated") from exc
    if set(found) != set(expected):
        raise ReleaseError("package member set does not match target manifest")
    return found


def _mode_matches(actual: int, expected: int) -> bool:
    if os.name == "nt":
        return bool(actual & 0o222) == bool(expected & 0o222)
    return stat.S_IMODE(actual) == expected


def _journal_path(root: Path, journal_arg: str | os.PathLike[str]) -> Path:
    journal = Path(journal_arg).expanduser().absolute()
    resolved = journal.resolve(strict=False)
    if journal.is_relative_to(root) or resolved.is_relative_to(root):
        raise ReleaseError("journal must be outside root")
    if journal.exists() or journal.is_symlink():
        raise ReleaseError("journal directory already exists")
    if not journal.parent.is_dir():
        raise ReleaseError("journal parent directory must already exist")
    return journal


def _is_protected_directory(root: Path, directory: Path) -> bool:
    try:
        rel = directory.relative_to(root)
    except ValueError:
        return True
    parts = tuple(part.casefold() for part in rel.parts)
    if not parts:
        return True
    if len(parts) == 1 and parts[0] in _PROTECTED_TOP_LEVEL:
        return True
    if parts[0] in {".env", ".git"}:
        return True
    if len(parts) >= 2 and parts[0] == "amv_bt" and parts[1] in {"data", ".ts_token"}:
        return True
    return False


def _cleanup_empty_parents(root: Path, file_path: Path) -> None:
    parent = file_path.parent
    while parent != root and parent.is_relative_to(root) and not _is_protected_directory(root, parent):
        if parent.is_symlink() or not parent.is_dir():
            break
        try:
            parent.rmdir()
        except OSError:
            break
        parent = parent.parent


def _write_atomically(path: Path, data: bytes, mode: int) -> None:
    temp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(prefix=".source-release-", dir=path.parent, delete=False) as stream:
            temp_name = stream.name
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp_name, mode)
        os.replace(temp_name, path)
        temp_name = None
    finally:
        if temp_name is not None:
            try:
                os.unlink(temp_name)
            except OSError:
                pass


def _write_journal_json(journal: Path, record: dict[str, Any]) -> None:
    payload = (json.dumps(record, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
    _write_atomically(journal / "journal.json", payload, 0o600)


def _create_parents(root: Path, file_path: Path, created_dirs: list[Path]) -> None:
    missing: list[Path] = []
    parent = file_path.parent
    while parent != root and not parent.exists():
        if parent.is_symlink():
            raise ReleaseError("symbolic link is forbidden in managed paths")
        missing.append(parent)
        parent = parent.parent
    if parent != root and (parent.is_symlink() or not parent.is_dir()):
        raise ReleaseError("managed path parent is not a directory")
    for directory in reversed(missing):
        directory.mkdir()
        created_dirs.append(directory)


def _snapshot_file(root: Path, journal: Path, entry: ManifestFile) -> dict[str, Any]:
    source = _managed_path(root, entry.path)
    try:
        info = source.stat()
        data = source.read_bytes()
    except OSError as exc:
        raise ReleaseError("current source changed during journal preparation") from exc
    if _hash_bytes(data) != entry.sha256:
        raise ReleaseError("current source changed during journal preparation")
    backup = journal / "before" / Path(*entry.path.split("/"))
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_bytes(data)
    os.chmod(backup, stat.S_IMODE(info.st_mode))
    return {"path": entry.path, "sha256": entry.sha256, "mode": stat.S_IMODE(info.st_mode)}


def _rollback_switch(
    root: Path,
    current: Manifest,
    target_changes: list[ManifestFile],
    changed_current: list[ManifestFile],
    journal: Path,
    record: dict[str, Any],
) -> None:
    current_paths = {entry.path for entry in current.files}
    backup_records = {item["path"]: item for item in record["backups"]}

    # Remove target-only files that reached their atomic replace, even if an
    # interrupt landed before the caller recorded that write as completed.
    for entry in reversed(target_changes):
        if entry.path in current_paths:
            continue
        path = _managed_path(root, entry.path)
        if not path.exists():
            continue
        if not path.is_file() or _hash_file(path) != entry.sha256 or not _mode_matches(
            stat.S_IMODE(path.stat().st_mode), entry.mode
        ):
            raise ReleaseError("unexpected target content during rollback")
        path.unlink()
        _cleanup_empty_parents(root, path)

    # Restore every changed before path from its verified snapshot. This also
    # covers an interrupt after unlink/replace but before the in-memory action
    # list was advanced.
    for entry in reversed(changed_current):
        backup = _recovery_backup_path(journal, entry.path)
        backup_record = backup_records.get(entry.path)
        if not backup_record:
            raise ReleaseError("journal backup record is missing")
        data = backup.read_bytes()
        original_mode = backup_record["mode"]
        if _hash_bytes(data) != entry.sha256 or not _mode_matches(
            stat.S_IMODE(backup.stat().st_mode), original_mode
        ):
            raise ReleaseError("journal backup failed rollback validation")
        path = _managed_path(root, entry.path)
        if path.exists():
            if not path.is_file():
                raise ReleaseError("unexpected path type during rollback")
            actual_hash = _hash_file(path)
            actual_mode = stat.S_IMODE(path.stat().st_mode)
            if actual_hash == entry.sha256 and _mode_matches(actual_mode, original_mode):
                continue
            target_entry = next((item for item in target_changes if item.path == entry.path), None)
            if target_entry is None or actual_hash != target_entry.sha256 or not _mode_matches(
                actual_mode, target_entry.mode
            ):
                raise ReleaseError("unexpected current content during rollback")
        else:
            _create_parents(root, path, [])
        _write_atomically(path, data, original_mode)


def _apply_switch(
    root: Path,
    current: Manifest,
    target: Manifest,
    package_files: dict[str, bytes],
    journal: Path,
) -> SwitchSummary:
    _validate_current(root, current)
    current_by_path = {entry.path: entry for entry in current.files}
    target_by_path = {entry.path: entry for entry in target.files}
    replaced: list[str] = []
    added: list[str] = []
    removed: list[str] = []
    unchanged: list[str] = []

    for entry in target.files:
        path = _managed_path(root, entry.path)
        if entry.path not in current_by_path:
            if path.exists() or path.is_symlink():
                raise ReleaseError("target path already exists outside current manifest")
            added.append(entry.path)
            continue
        existing_mode = stat.S_IMODE(path.stat().st_mode)
        current_entry = current_by_path[entry.path]
        if current_entry.sha256 != entry.sha256 or not _mode_matches(existing_mode, entry.mode):
            replaced.append(entry.path)
        else:
            unchanged.append(entry.path)
    for entry in current.files:
        if entry.path not in target_by_path:
            removed.append(entry.path)

    summary = SwitchSummary(
        len(replaced), len(added), len(removed), current.sha256, target.sha256, str(journal)
    )
    changed_current = [entry for entry in current.files if entry.path in set(replaced + removed)]
    target_changes = [entry for entry in target.files if entry.path in set(replaced + added)]
    record: dict[str, Any] = {
        "version": 2,
        "root": str(root),
        "before_manifest_sha256": current.sha256,
        "after_manifest_sha256": target.sha256,
        "counts": {"replaced": len(replaced), "added": len(added), "removed": len(removed)},
        "actions": [
            {"path": path, "action": "replace", "before_sha256": current_by_path[path].sha256,
             "after_sha256": target_by_path[path].sha256, "after_mode": target_by_path[path].mode}
            for path in replaced
        ] + [
            {"path": path, "action": "add", "after_sha256": target_by_path[path].sha256,
             "after_mode": target_by_path[path].mode}
            for path in added
        ] + [
            {"path": path, "action": "remove", "before_sha256": current_by_path[path].sha256}
            for path in removed
        ] + [
            {"path": path, "action": "unchanged", "before_sha256": current_by_path[path].sha256,
             "after_sha256": target_by_path[path].sha256, "mode": target_by_path[path].mode}
            for path in unchanged
        ],
        "result": "preparing",
        "completed_actions": [],
        "backups": [],
    }

    try:
        journal.mkdir(mode=0o700)
    except OSError as exc:
        raise ReleaseError("journal directory could not be created") from exc

    removed_paths: list[str] = []
    installed_paths: list[str] = []
    created_dirs: list[Path] = []
    mutation_started = False
    try:
        (journal / "before").mkdir()
        for entry in changed_current:
            record["backups"].append(_snapshot_file(root, journal, entry))
        _validate_current(root, current)
        _write_journal_json(journal, record)

        for entry in changed_current:
            path = _managed_path(root, entry.path)
            mutation_started = True
            path.unlink()
            removed_paths.append(entry.path)
            _cleanup_empty_parents(root, path)
            record["completed_actions"].append({"path": entry.path, "action": "remove-before-write"})
            _write_journal_json(journal, record)

        for entry in target_changes:
            path = _managed_path(root, entry.path)
            _create_parents(root, path, created_dirs)
            if path.exists() or path.is_symlink():
                raise ReleaseError("target path appeared during apply")
            mutation_started = True
            _write_atomically(path, package_files[entry.path], entry.mode)
            installed_paths.append(entry.path)
            record["completed_actions"].append({"path": entry.path, "action": "write"})
            _write_journal_json(journal, record)

        _validate_current(root, target)
        record["result"] = "applied"
        _write_journal_json(journal, record)
        return summary
    except BaseException as exc:
        # A journal may have been created before any source mutation. Retain it
        # as the audit/recovery point whenever preparation or apply has begun.
        rollback_error: BaseException | None = None
        try:
            if mutation_started or created_dirs:
                _rollback_switch(root, current, target_changes, changed_current, journal, record)
                for directory in reversed(created_dirs):
                    if directory.exists() and directory.is_dir() and not _is_protected_directory(root, directory):
                        try:
                            directory.rmdir()
                        except OSError:
                            pass
                record["result"] = "rolled_back"
                record["failure_type"] = type(exc).__name__
                record["rollback"] = "completed"
                _write_journal_json(journal, record)
            else:
                record["result"] = "preparation_failed"
                record["failure_type"] = type(exc).__name__
                _write_journal_json(journal, record)
        except BaseException as rollback_exc:
            rollback_error = rollback_exc
            record["result"] = "rollback_failed"
            record["failure_type"] = type(exc).__name__
            record["rollback_failure_type"] = type(rollback_exc).__name__
            try:
                _write_journal_json(journal, record)
            except Exception:
                pass
        if rollback_error is not None:
            raise ReleaseError(f"apply failed and rollback failed; journal retained at {journal}") from exc
        raise ReleaseError(f"apply failed and journal retained at {journal}") from exc


def _run_verify(root_arg: str, manifest_arg: str) -> Manifest:
    root = _resolve_root(root_arg)
    manifest = _read_manifest(manifest_arg)
    _validate_current(root, manifest)
    return manifest


def _run_switch(args: argparse.Namespace) -> SwitchSummary:
    root = _resolve_root(args.root)
    journal = _journal_path(root, args.journal)
    current = _read_manifest(args.current_manifest)
    target = _read_manifest(args.target_manifest)
    _validate_current(root, current)
    package_files = _validate_package(args.package, target)

    # Preflight every target path before a journal is created or source is changed.
    for entry in target.files:
        path = _managed_path(root, entry.path)
        if entry.path not in {item.path for item in current.files} and (path.exists() or path.is_symlink()):
            raise ReleaseError("target path already exists outside current manifest")
    current_by_path = {entry.path: entry for entry in current.files}
    replaced = added = removed = 0
    for entry in target.files:
        if entry.path not in current_by_path:
            added += 1
        else:
            path = _managed_path(root, entry.path)
            if current_by_path[entry.path].sha256 != entry.sha256 or not _mode_matches(stat.S_IMODE(path.stat().st_mode), entry.mode):
                replaced += 1
    target_paths = {entry.path for entry in target.files}
    removed = sum(1 for entry in current.files if entry.path not in target_paths)
    summary = SwitchSummary(replaced, added, removed, current.sha256, target.sha256, str(journal) if args.apply else None)
    if not args.apply:
        return summary
    return _apply_switch(root, current, target, package_files, journal)


def _recovery_journal_dir(root: Path, journal_arg: str | os.PathLike[str]) -> Path:
    candidate = Path(journal_arg).expanduser().absolute()
    if candidate.is_symlink():
        raise ReleaseError("journal directory cannot be a symbolic link")
    try:
        journal = candidate.resolve(strict=True)
    except OSError as exc:
        raise ReleaseError("journal directory is unavailable") from exc
    if not journal.is_dir():
        raise ReleaseError("journal must be a directory")
    if candidate.is_relative_to(root) or journal.is_relative_to(root):
        raise ReleaseError("journal must be outside root")
    return journal


def _recovery_backup_path(journal: Path, rel_path: str) -> Path:
    path = journal / "before"
    try:
        if path.is_symlink() or not path.is_dir():
            raise ReleaseError("journal backup directory is missing or unsafe")
        components = rel_path.split("/")
        for index, component in enumerate(components):
            path = path / component
            if path.is_symlink():
                raise ReleaseError("symbolic links are forbidden in journal backups")
            if index < len(components) - 1 and path.exists() and not path.is_dir():
                raise ReleaseError("journal backup parent is not a directory")
            if not path.resolve(strict=False).is_relative_to(journal):
                raise ReleaseError("journal backup escapes journal directory")
    except OSError as exc:
        raise ReleaseError("journal backup path could not be resolved") from exc
    if not path.exists() or not path.is_file():
        raise ReleaseError("journal backup file is missing")
    return path


def _load_recovery_record(root: Path, journal: Path) -> tuple[dict[str, Any], dict[str, tuple[bytes, int]]]:
    journal_file = journal / "journal.json"
    if journal_file.is_symlink() or not journal_file.is_file():
        raise ReleaseError("journal record is missing or unsafe")
    try:
        raw = journal_file.read_bytes()
        record = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ReleaseError("journal record is not valid UTF-8 JSON") from exc
    if not isinstance(record, dict) or record.get("version") != 2:
        raise ReleaseError("unsupported journal version")
    if record.get("root") != str(root):
        raise ReleaseError("journal root does not match requested root")
    allowed_results = {
        "preparing", "preparation_failed", "recovering", "rollback_failed", "rolled_back", "recovered"
    }
    if record.get("result") not in allowed_results:
        raise ReleaseError("journal result is not recoverable")
    for name in ("before_manifest_sha256", "after_manifest_sha256"):
        if not isinstance(record.get(name), str) or not _SHA256.fullmatch(record[name]):
            raise ReleaseError("journal manifest hash is invalid")
    actions = record.get("actions")
    backups = record.get("backups")
    counts = record.get("counts")
    if not isinstance(actions, list) or not isinstance(backups, list) or not isinstance(counts, dict):
        raise ReleaseError("journal actions or backups are invalid")

    action_paths: set[str] = set()
    expected_backups: dict[str, str] = {}
    action_counts = {"replace": 0, "add": 0, "remove": 0}
    for action in actions:
        if not isinstance(action, dict):
            raise ReleaseError("journal action is invalid")
        kind = action.get("action")
        path = _validate_manifest_path(action.get("path"))
        folded = path.casefold()
        if folded in action_paths:
            raise ReleaseError("journal contains duplicate action paths")
        action_paths.add(folded)
        if kind == "replace":
            required = {"path", "action", "before_sha256", "after_sha256", "after_mode"}
            expected_backups[path] = action.get("before_sha256")
            action_counts[kind] += 1
        elif kind == "add":
            required = {"path", "action", "after_sha256", "after_mode"}
            action_counts[kind] += 1
        elif kind == "remove":
            required = {"path", "action", "before_sha256"}
            expected_backups[path] = action.get("before_sha256")
            action_counts[kind] += 1
        elif kind == "unchanged":
            required = {"path", "action", "before_sha256", "after_sha256", "mode"}
        else:
            raise ReleaseError("journal action type is invalid")
        if set(action) != required:
            raise ReleaseError("journal action fields are invalid")
        for field in ("before_sha256", "after_sha256"):
            if field in action and (not isinstance(action[field], str) or not _SHA256.fullmatch(action[field])):
                raise ReleaseError("journal action hash is invalid")
            if field in action:
                action[field] = action[field].lower()
        for field in ("after_mode", "mode"):
            if field in action and (type(action[field]) is not int or not 0 <= action[field] <= 0o777):
                raise ReleaseError("journal action mode is invalid")
        if kind == "unchanged" and action["before_sha256"] != action["after_sha256"]:
            raise ReleaseError("unchanged journal action has conflicting hashes")

    if set(counts) != {"replaced", "added", "removed"} or any(
        type(counts.get(field)) is not int or counts[field] != expected
        for field, expected in (("replaced", action_counts["replace"]),
                                ("added", action_counts["add"]),
                                ("removed", action_counts["remove"]))
    ):
        raise ReleaseError("journal counts do not match actions")

    backup_data: dict[str, tuple[bytes, int]] = {}
    for backup in backups:
        if not isinstance(backup, dict) or set(backup) != {"path", "sha256", "mode"}:
            raise ReleaseError("journal backup record is invalid")
        path = _validate_manifest_path(backup["path"])
        if path in backup_data or path not in expected_backups:
            raise ReleaseError("journal backup set does not match actions")
        digest = backup["sha256"]
        mode = backup["mode"]
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            raise ReleaseError("journal backup hash is invalid")
        if type(mode) is not int or not 0 <= mode <= 0o777:
            raise ReleaseError("journal backup mode is invalid")
        if digest.lower() != str(expected_backups[path]).lower():
            raise ReleaseError("journal backup hash does not match before action")
        backup_path = _recovery_backup_path(journal, path)
        try:
            data = backup_path.read_bytes()
            actual_mode = stat.S_IMODE(backup_path.stat().st_mode)
        except OSError as exc:
            raise ReleaseError("journal backup could not be read") from exc
        if _hash_bytes(data) != digest.lower():
            raise ReleaseError("journal backup hash mismatch")
        if not _mode_matches(actual_mode, mode):
            raise ReleaseError("journal backup mode mismatch")
        backup_data[path] = (data, mode)
    if set(backup_data) != set(expected_backups):
        raise ReleaseError("journal backup set does not match actions")
    return record, backup_data


def _inspect_recovery_state(
    root: Path,
    action: dict[str, Any],
    backup_data: dict[str, tuple[bytes, int]],
) -> str:
    path = _managed_path(root, action["path"])
    if not path.exists():
        if action["action"] == "unchanged":
            raise ReleaseError("unexpected missing unchanged source during recovery")
        return "missing"
    if not path.is_file():
        raise ReleaseError("unexpected non-file recovery path")
    try:
        digest = _hash_file(path)
        mode = stat.S_IMODE(path.stat().st_mode)
    except OSError as exc:
        raise ReleaseError("recovery path could not be read") from exc

    kind = action["action"]
    if kind in {"replace", "remove"}:
        before_hash = action["before_sha256"]
        before_mode = backup_data[action["path"]][1]
        if digest == before_hash and _mode_matches(mode, before_mode):
            return "before"
        if kind == "replace" and digest == action["after_sha256"] and _mode_matches(mode, action["after_mode"]):
            return "after"
    elif kind == "add":
        if digest == action["after_sha256"] and _mode_matches(mode, action["after_mode"]):
            return "after"
    elif kind == "unchanged":
        if digest == action["before_sha256"] and _mode_matches(mode, action["mode"]):
            return "before"
    raise ReleaseError("unexpected current content or mode in recovery path")


def _run_recover(args: argparse.Namespace) -> RecoverySummary:
    root = _resolve_root(args.root)
    journal = _recovery_journal_dir(root, args.journal)
    record, backup_data = _load_recovery_record(root, journal)
    actions = record["actions"]
    states = {action["path"]: _inspect_recovery_state(root, action, backup_data) for action in actions}
    restore = sum(
        1 for action in actions
        if action["action"] in {"replace", "remove"} and states[action["path"]] != "before"
    )
    remove_added = sum(
        1 for action in actions if action["action"] == "add" and states[action["path"]] == "after"
    )
    summary = RecoverySummary(
        restore, remove_added, record["before_manifest_sha256"], record["after_manifest_sha256"], str(journal)
    )
    if not args.apply:
        return summary

    record["result"] = "recovering"
    record.setdefault("recovery_completed_actions", [])
    try:
        _write_journal_json(journal, record)
        # Remove known target-only files first so old paths can be restored
        # even when the source and target snapshots change directory shape.
        for action in actions:
            if action["action"] != "add":
                continue
            state = _inspect_recovery_state(root, action, backup_data)
            if state == "after":
                path = _managed_path(root, action["path"])
                if _hash_file(path) != action["after_sha256"]:
                    raise ReleaseError("recovery path changed while applying")
                path.unlink()
                _cleanup_empty_parents(root, path)
                record["recovery_completed_actions"].append({"path": action["path"], "action": "remove-added"})
                _write_journal_json(journal, record)

        for action in actions:
            if action["action"] not in {"replace", "remove"}:
                continue
            state = _inspect_recovery_state(root, action, backup_data)
            if state == "before":
                continue
            path = _managed_path(root, action["path"])
            _create_parents(root, path, [])
            data, mode = backup_data[action["path"]]
            _write_atomically(path, data, mode)
            record["recovery_completed_actions"].append({"path": action["path"], "action": "restore-before"})
            _write_journal_json(journal, record)

        for action in actions:
            final_state = _inspect_recovery_state(root, action, backup_data)
            if action["action"] == "add":
                if final_state != "missing":
                    raise ReleaseError("recovery left a target-only source file")
            elif final_state != "before":
                raise ReleaseError("recovery did not restore the before state")
        record["result"] = "recovered"
        _write_journal_json(journal, record)
    except BaseException as exc:
        record["result"] = "recovering"
        record["last_recovery_failure_type"] = type(exc).__name__
        try:
            _write_journal_json(journal, record)
        except BaseException:
            pass
        raise ReleaseError(f"recovery failed; journal retained at {journal}") from exc
    return summary


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Validate and switch manifest-managed source files")
    commands = parser.add_subparsers(dest="command", required=True)
    verify = commands.add_parser("verify", help="verify source files against a manifest")
    verify.add_argument("--root", required=True)
    verify.add_argument("--manifest", required=True)
    switch = commands.add_parser("switch", help="validate or apply a source snapshot switch")
    switch.add_argument("--root", required=True)
    switch.add_argument("--current-manifest", required=True)
    switch.add_argument("--target-manifest", required=True)
    switch.add_argument("--package", required=True)
    switch.add_argument("--journal", required=True)
    switch.add_argument("--apply", action="store_true", help="write the validated target snapshot")
    recover = commands.add_parser("recover", help="restore the before snapshot recorded by a journal")
    recover.add_argument("--root", required=True)
    recover.add_argument("--journal", required=True)
    recover.add_argument("--apply", action="store_true", help="restore the validated before snapshot")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "verify":
            manifest = _run_verify(args.root, args.manifest)
            print(f"OK files={len(manifest.files)} manifest_sha256={manifest.sha256}")
            return 0
        if args.command == "switch":
            summary = _run_switch(args)
            state = "APPLIED" if args.apply else "DRY_RUN"
            fields = [
                state,
                f"replaced={summary.replaced}",
                f"added={summary.added}",
                f"removed={summary.removed}",
                f"before_manifest_sha256={summary.before_manifest_sha256}",
                f"after_manifest_sha256={summary.after_manifest_sha256}",
            ]
            if summary.journal:
                fields.append(f"journal={summary.journal}")
        else:
            summary = _run_recover(args)
            state = "RECOVERED" if args.apply else "DRY_RUN"
            fields = [
                state,
                f"restore={summary.restore}",
                f"remove_added={summary.remove_added}",
                f"before_manifest_sha256={summary.before_manifest_sha256}",
                f"after_manifest_sha256={summary.after_manifest_sha256}",
                f"journal={summary.journal}",
            ]
        print(" ".join(fields))
        return 0
    except ReleaseError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("error: interrupted; retry with the journal recovery command", file=sys.stderr)
        return 130
    except Exception as exc:
        # Do not echo arbitrary filesystem or archive errors that could contain data.
        print(f"error: operation failed ({type(exc).__name__})", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
