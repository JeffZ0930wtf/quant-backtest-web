"""Stage, verify, finalize, or restore the allowlisted legacy AMV data migration.

The command copies the active AMV series and optional reference CSVs into the
configured data root, and keeps a byte-for-byte copy of every migrated file in
an external archive. The legacy source is removed only by an explicit
``finalize --apply`` after the application path switch has been validated.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MANIFEST_NAME = "manifest.json"
MANIFEST_VERSION = 1

DATA_FILE_ALLOWLIST = (
    "allA.csv",
    "amv_partial.npy",
    "amv_pre2014_raw.csv",
    "amv_ts.csv",
    "amv_ts_progress.csv",
    "amv_ts_state.pkl",
    "bear.csv",
    "calendar.json",
    "csi1000.csv",
    "csi1000_qfq.csv",
    "csi300.csv",
    "csi500.csv",
    "divlow_px.csv",
    "divlow_tr.csv",
    "entries.csv",
    "entry_grid.csv",
    "entry_grid_ref.csv",
    "etf510050.csv",
    "etf510300.csv",
    "etf510500.csv",
    "etf512100.csv",
    "etf512100_qfq.csv",
    "etf512100_ts.csv",
    "etf512890.csv",
    "etf563300.csv",
    "floor2d.csv",
    "floor2d_x15.csv",
    "floor500.csv",
    "idx2000.csv",
    "idx300.csv",
    "idx500.csv",
    "idx50.csv",
    "idx852_ts.csv",
    "lever2.csv",
    "lever3.csv",
    "lever5.csv",
    "lever.csv",
    "macd_exit.csv",
    "ma_sweep2.csv",
    "multi_etf.csv",
    "nav_15x.csv",
    "nav_etf_2016.csv",
    "nav_idx_2014.csv",
    "nav_win5.csv",
    "nav_win_compare.csv",
    "part3.csv",
    "part.csv",
    "peak_sweep.csv",
    "regime.csv",
    "results_baseline.json",
    "roll5.csv",
    "sens_grid.csv",
    "shcomp.csv",
    "slowbull.csv",
    "state.json",
    "trades_etf_2016.csv",
    "trades_etf_full.csv",
    "trades_idx_2014.csv",
    "validate_64d.csv",
    "win5.csv",
    "win5_rolling.csv",
    "win_compare.csv",
    "yearly_etf.csv",
)

BACKUP_DIR_ALLOWLIST = (
    "_bak_amv_extend_20261207_114848",
    "_bak_amv_extend_20261207_114952",
)
BACKUP_FILE_ALLOWLIST = ("amv_partial.npy", "calendar.json")

# These CSVs are still inputs to explicit amv_reference declarations or to
# build_warehouse's local market-data fallback. They retain their own prices.
REFERENCE_DATA_ALLOWLIST = frozenset(
    {
        "csi1000.csv",
        "csi1000_qfq.csv",
        "csi300.csv",
        "csi500.csv",
        "etf510050.csv",
        "etf510300.csv",
        "etf510500.csv",
        "etf512100.csv",
        "etf512100_qfq.csv",
        "etf512890.csv",
        "etf563300.csv",
        "idx2000.csv",
        "idx300.csv",
        "idx50.csv",
        "idx500.csv",
        "idx852_ts.csv",
        "shcomp.csv",
    }
)

ACTIVE_SERIES_ALLOWLIST = {
    "amv_partial.npy": "series/amv/amv_partial.npy",
    "calendar.json": "series/amv/calendar.json",
}


class ArchiveError(RuntimeError):
    """Raised when a requested migration would exceed the fixed AMV scope."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")  # noqa: UP017 -- Python 3.10 compatibility


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _reject_symlink_components(path: Path) -> None:
    absolute = Path(os.path.abspath(path))
    components = [*reversed(absolute.parents), absolute]
    for component in components:
        if component.is_symlink():
            raise ArchiveError(f"symlink path component is not allowed: {component}")


def _required_absolute(path_text: str, label: str, *, must_exist: bool) -> Path:
    candidate = Path(path_text).expanduser()
    if not candidate.is_absolute():
        raise ArchiveError(f"{label} must be an absolute path: {path_text}")
    if ".." in candidate.parts:
        raise ArchiveError(f"{label} must not contain parent traversal: {path_text}")
    _reject_symlink_components(candidate)
    resolved = candidate.resolve(strict=False)
    if must_exist and not resolved.is_dir():
        raise ArchiveError(f"{label} must be an existing directory: {resolved}")
    return resolved


def _roots(args: argparse.Namespace) -> tuple[Path, Path, Path, Path]:
    project_root = _required_absolute(args.project_root, "project root", must_exist=True)
    legacy_root = _required_absolute(args.legacy_root, "legacy root", must_exist=True)
    data_dir = _required_absolute(args.data_dir, "data root", must_exist=False)
    archive_root = _required_absolute(args.archive_root, "archive root", must_exist=False)

    allowed_legacy_roots = {project_root / "amv_bt", project_root.parent / "amv_bt"}
    if legacy_root not in allowed_legacy_roots:
        raise ArchiveError(
            "legacy root must be the project amv_bt directory or its sibling: "
            f"{legacy_root}"
        )
    legacy_data = legacy_root / "data"
    if legacy_data.is_symlink() or (legacy_data.exists() and not legacy_data.is_dir()):
        raise ArchiveError(f"legacy data path must be a real directory: {legacy_data}")
    if args.command == "prepare" and not legacy_data.is_dir():
        raise ArchiveError(f"legacy data directory is missing: {legacy_data}")
    if _is_within(data_dir, legacy_root) or _is_within(legacy_root, data_dir):
        raise ArchiveError("legacy root and configured data root must not overlap")
    for label, path in (("archive root", archive_root),):
        if any(_is_within(path, root) or _is_within(root, path) for root in (project_root, legacy_root, data_dir)):
            raise ArchiveError(f"{label} must be outside the project, legacy, and configured data roots")
    return project_root, legacy_root, data_dir, archive_root


def _hash_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
            size += len(block)
    return digest.hexdigest(), size


def _checked_file(path: Path) -> tuple[str, int, int, int]:
    _reject_symlink_components(path)
    if path.is_symlink() or not path.is_file():
        raise ArchiveError(f"allowlisted source must be a regular file: {path}")
    sha256, size = _hash_file(path)
    metadata = path.stat(follow_symlinks=False)
    return sha256, size, stat.S_IMODE(metadata.st_mode), metadata.st_mtime_ns


def _allowlisted_source_paths(legacy_root: Path) -> list[Path]:
    data_dir = legacy_root / "data"
    paths = [data_dir / name for name in DATA_FILE_ALLOWLIST]
    for backup_dir in BACKUP_DIR_ALLOWLIST:
        paths.extend(data_dir / backup_dir / name for name in BACKUP_FILE_ALLOWLIST)
    return paths


def _allowlisted_source_rels() -> set[str]:
    relative_paths = {f"data/{name}" for name in DATA_FILE_ALLOWLIST}
    for backup_dir in BACKUP_DIR_ALLOWLIST:
        relative_paths.update(
            f"data/{backup_dir}/{name}" for name in BACKUP_FILE_ALLOWLIST
        )
    return relative_paths


def _unprocessed_paths(legacy_root: Path) -> list[str]:
    data_dir = legacy_root / "data"
    if not data_dir.exists():
        return []
    known_top_level = set(DATA_FILE_ALLOWLIST) | set(BACKUP_DIR_ALLOWLIST)
    unprocessed: list[str] = []
    for path in sorted(data_dir.iterdir(), key=lambda item: item.name):
        if path.name not in known_top_level:
            unprocessed.append(path.relative_to(legacy_root).as_posix())
            continue
        if path.name in BACKUP_DIR_ALLOWLIST:
            if path.is_symlink() or not path.is_dir():
                unprocessed.append(path.relative_to(legacy_root).as_posix())
                continue
            known_children = set(BACKUP_FILE_ALLOWLIST)
            for child in sorted(path.iterdir(), key=lambda item: item.name):
                if child.name not in known_children:
                    unprocessed.append(child.relative_to(legacy_root).as_posix())
    return sorted(unprocessed)


def _destination_for(source: Path, legacy_root: Path) -> tuple[str | None, str]:
    if source.parent == legacy_root / "data" and source.name in ACTIVE_SERIES_ALLOWLIST:
        return ACTIVE_SERIES_ALLOWLIST[source.name], "series"
    if source.parent == legacy_root / "data" and source.name in REFERENCE_DATA_ALLOWLIST:
        return f"reference/amv/{source.name}", "reference"
    return None, "archive"


def _build_manifest(
    project_root: Path, legacy_root: Path, data_dir: Path, archive_root: Path
) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    for source in _allowlisted_source_paths(legacy_root):
        sha256, size, mode, mtime_ns = _checked_file(source)
        destination_rel, category = _destination_for(source, legacy_root)
        source_rel = source.relative_to(legacy_root).as_posix()
        entries.append(
            {
                "source_rel": source_rel,
                "archive_rel": f"files/amv_bt/{source_rel}",
                "destination_rel": destination_rel,
                "category": category,
                "size": size,
                "sha256": sha256,
                "mode": mode,
                "mtime_ns": mtime_ns,
            }
        )
    return {
        "manifest_version": MANIFEST_VERSION,
        "state": "prepared",
        "created_at": _now(),
        "project_root": str(project_root),
        "legacy_root": str(legacy_root),
        "data_dir": str(data_dir),
        "archive_root": str(archive_root),
        "entries": entries,
        "unprocessed": _unprocessed_paths(legacy_root),
    }


def _entry_paths(
    entry: dict[str, Any], legacy_root: Path, data_dir: Path, archive_root: Path
) -> tuple[Path, Path | None, Path]:
    source_rel = Path(str(entry["source_rel"]))
    archive_rel = Path(str(entry["archive_rel"]))
    if source_rel.is_absolute() or ".." in source_rel.parts:
        raise ArchiveError(f"invalid source path in manifest: {source_rel}")
    if archive_rel.is_absolute() or ".." in archive_rel.parts:
        raise ArchiveError(f"invalid archive path in manifest: {archive_rel}")
    destination_rel_text = entry.get("destination_rel")
    destination = None
    if destination_rel_text is not None:
        destination_rel = Path(str(destination_rel_text))
        if destination_rel.is_absolute() or ".." in destination_rel.parts:
            raise ArchiveError(f"invalid destination path in manifest: {destination_rel}")
        destination = data_dir / destination_rel
    return legacy_root / source_rel, destination, archive_root / archive_rel


def _read_manifest(
    project_root: Path, legacy_root: Path, data_dir: Path, archive_root: Path
) -> dict[str, Any]:
    manifest_path = archive_root / MANIFEST_NAME
    if not manifest_path.is_file() or manifest_path.is_symlink():
        raise ArchiveError(f"archive manifest is missing: {manifest_path}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ArchiveError(f"cannot read archive manifest: {manifest_path}") from exc
    if not isinstance(manifest, dict):
        raise ArchiveError("archive manifest root must be a JSON object")
    if manifest.get("manifest_version") != MANIFEST_VERSION:
        raise ArchiveError("unsupported AMV archive manifest version")
    expected_roots = {
        "project_root": str(project_root),
        "legacy_root": str(legacy_root),
        "data_dir": str(data_dir),
        "archive_root": str(archive_root),
    }
    if any(manifest.get(key) != value for key, value in expected_roots.items()):
        raise ArchiveError("manifest roots do not match the explicitly supplied paths")
    if not isinstance(manifest.get("entries"), list):
        raise ArchiveError("manifest entries are invalid")
    seen: set[str] = set()
    expected_sources = _allowlisted_source_rels()
    for entry in manifest["entries"]:
        if not isinstance(entry, dict):
            raise ArchiveError("manifest entry is invalid")
        source_rel = str(entry.get("source_rel", ""))
        if source_rel not in expected_sources or source_rel in seen:
            raise ArchiveError(f"manifest source is not in the fixed AMV allowlist: {source_rel}")
        seen.add(source_rel)
        source = legacy_root / source_rel
        expected_destination, expected_category = _destination_for(source, legacy_root)
        if entry.get("archive_rel") != f"files/amv_bt/{source_rel}":
            raise ArchiveError(f"manifest archive path is invalid for {source_rel}")
        if entry.get("destination_rel") != expected_destination or entry.get("category") != expected_category:
            raise ArchiveError(f"manifest destination/category is invalid for {source_rel}")
        digest = str(entry.get("sha256", ""))
        if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
            raise ArchiveError(f"manifest SHA-256 is invalid for {source_rel}")
        if type(entry.get("size")) is not int or int(entry["size"]) < 0:
            raise ArchiveError(f"manifest file size is invalid for {source_rel}")
    if seen != expected_sources:
        missing = sorted(expected_sources - seen)
        raise ArchiveError(f"manifest does not cover the full AMV allowlist: {missing}")
    return manifest


def _preflight_copy(source: Path, destination: Path, sha256: str) -> None:
    _reject_symlink_components(destination)
    if destination.exists():
        if destination.is_symlink() or not destination.is_file():
            raise ArchiveError(f"copy target is not a regular file: {destination}")
        actual_sha256, _size = _hash_file(destination)
        if actual_sha256 != sha256:
            raise ArchiveError(f"copy target already contains different bytes: {destination}")


def _copy_verified(source: Path, destination: Path, sha256: str, size: int) -> bool:
    """Copy bytes and metadata atomically; return whether this call created a file."""

    _reject_symlink_components(source)
    _preflight_copy(source, destination, sha256)
    if destination.exists():
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.tmp")
    try:
        with source.open("rb") as source_stream, temporary.open("xb") as target_stream:
            shutil.copyfileobj(source_stream, target_stream, length=1024 * 1024)
        shutil.copystat(source, temporary, follow_symlinks=False)
        copied_sha256, copied_size = _hash_file(temporary)
        if copied_sha256 != sha256 or copied_size != size:
            raise ArchiveError(f"copied file failed size/hash verification: {destination}")
        os.replace(temporary, destination)
        return True
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _write_manifest(archive_root: Path, manifest: dict[str, Any]) -> None:
    archive_root.mkdir(parents=True, exist_ok=True)
    manifest_path = archive_root / MANIFEST_NAME
    temporary = archive_root / f".{MANIFEST_NAME}.{uuid.uuid4().hex}.tmp"
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, manifest_path)


def _cleanup_created(paths: list[Path], roots: tuple[Path, ...]) -> None:
    for path in reversed(paths):
        try:
            if path.is_file() and not path.is_symlink():
                path.unlink()
        except OSError:
            pass
    for root in roots:
        parents = sorted(
            {parent for path in paths if _is_within(path, root) for parent in path.parents if _is_within(parent, root)},
            key=lambda item: len(item.parts),
            reverse=True,
        )
        for parent in parents:
            try:
                parent.rmdir()
            except OSError:
                pass


def _prepare(
    project_root: Path, legacy_root: Path, data_dir: Path, archive_root: Path, *, apply: bool
) -> dict[str, Any]:
    manifest_path = archive_root / MANIFEST_NAME
    if manifest_path.exists():
        raise ArchiveError(f"archive manifest already exists: {manifest_path}")
    manifest = _build_manifest(project_root, legacy_root, data_dir, archive_root)
    if not apply:
        return manifest

    planned_copies: list[tuple[Path, Path, str, int]] = []
    for entry in manifest["entries"]:
        source, destination, archived = _entry_paths(entry, legacy_root, data_dir, archive_root)
        sha256 = str(entry["sha256"])
        size = int(entry["size"])
        planned_copies.append((source, archived, sha256, size))
        if destination is not None:
            planned_copies.append((source, destination, sha256, size))
    for source, destination, sha256, _size in planned_copies:
        if _hash_file(source)[0] != sha256:
            raise ArchiveError(f"source changed while the migration was being prepared: {source}")
        _preflight_copy(source, destination, sha256)

    created: list[Path] = []
    try:
        for source, destination, sha256, size in planned_copies:
            if _copy_verified(source, destination, sha256, size):
                created.append(destination)
        _write_manifest(archive_root, manifest)
    except Exception:
        _cleanup_created(created, (archive_root, data_dir))
        raise
    return manifest


def _verify_entry_copies(
    entry: dict[str, Any], legacy_root: Path, data_dir: Path, archive_root: Path
) -> None:
    source, destination, archived = _entry_paths(entry, legacy_root, data_dir, archive_root)
    expected_hash = str(entry["sha256"])
    expected_size = int(entry["size"])
    for label, path in (("archive", archived), ("active destination", destination)):
        if path is None:
            continue
        _reject_symlink_components(path)
        if not path.is_file() or path.is_symlink():
            raise ArchiveError(f"{label} copy is missing or unsafe: {path}")
        actual_hash, actual_size = _hash_file(path)
        if actual_hash != expected_hash or actual_size != expected_size:
            raise ArchiveError(f"{label} copy failed size/hash verification: {path}")
    _reject_symlink_components(source)
    if source.exists():
        if source.is_symlink() or not source.is_file():
            raise ArchiveError(f"legacy source is not a regular file: {source}")
        actual_hash, actual_size = _hash_file(source)
        if actual_hash != expected_hash or actual_size != expected_size:
            raise ArchiveError(f"legacy source changed after preparation: {source}")


def _finalize(
    project_root: Path, legacy_root: Path, data_dir: Path, archive_root: Path, *, apply: bool
) -> dict[str, Any]:
    manifest = _read_manifest(project_root, legacy_root, data_dir, archive_root)
    if manifest["state"] not in {"prepared", "finalized", "restored"}:
        raise ArchiveError(f"cannot finalize archive in state {manifest['state']!r}")
    for entry in manifest["entries"]:
        _verify_entry_copies(entry, legacy_root, data_dir, archive_root)
    manifest["unprocessed"] = _unprocessed_paths(legacy_root)
    if not apply:
        return manifest
    if manifest["state"] == "finalized":
        return manifest

    for entry in manifest["entries"]:
        source, _destination, _archived = _entry_paths(entry, legacy_root, data_dir, archive_root)
        _reject_symlink_components(source)
        source.unlink(missing_ok=True)
    legacy_data = legacy_root / "data"
    for backup_name in BACKUP_DIR_ALLOWLIST:
        backup_dir = legacy_data / backup_name
        if backup_dir.is_dir() and not backup_dir.is_symlink():
            try:
                backup_dir.rmdir()
            except OSError:
                pass
    if legacy_data.is_dir() and not legacy_data.is_symlink():
        try:
            legacy_data.rmdir()
        except OSError:
            pass
    manifest["state"] = "finalized"
    manifest["finalized_at"] = _now()
    manifest["unprocessed"] = _unprocessed_paths(legacy_root)
    _write_manifest(archive_root, manifest)
    return manifest


def _restore(
    project_root: Path, legacy_root: Path, data_dir: Path, archive_root: Path, *, apply: bool
) -> dict[str, Any]:
    manifest = _read_manifest(project_root, legacy_root, data_dir, archive_root)
    if manifest["state"] not in {"prepared", "finalized", "restored"}:
        raise ArchiveError(f"cannot restore archive in state {manifest['state']!r}")

    planned_copies: list[tuple[Path, Path, str, int]] = []
    for entry in manifest["entries"]:
        source, _destination, archived = _entry_paths(entry, legacy_root, data_dir, archive_root)
        sha256 = str(entry["sha256"])
        size = int(entry["size"])
        if not archived.is_file() or archived.is_symlink():
            raise ArchiveError(f"archive source is missing or unsafe: {archived}")
        _reject_symlink_components(archived)
        actual_hash, actual_size = _hash_file(archived)
        if actual_hash != sha256 or actual_size != size:
            raise ArchiveError(f"archive source failed size/hash verification: {archived}")
        _preflight_copy(archived, source, sha256)
        planned_copies.append((archived, source, sha256, size))

    if not apply:
        return manifest
    created: list[Path] = []
    try:
        for source, destination, sha256, size in planned_copies:
            if _copy_verified(source, destination, sha256, size):
                created.append(destination)
        manifest["state"] = "restored"
        manifest["restored_at"] = _now()
        manifest["unprocessed"] = _unprocessed_paths(legacy_root)
        _write_manifest(archive_root, manifest)
    except Exception:
        _cleanup_created(created, (legacy_root,))
        raise
    return manifest


def _verify(
    project_root: Path, legacy_root: Path, data_dir: Path, archive_root: Path
) -> dict[str, Any]:
    manifest = _read_manifest(project_root, legacy_root, data_dir, archive_root)
    state = manifest["state"]
    manifest["unprocessed"] = _unprocessed_paths(legacy_root)
    if state not in {"prepared", "finalized", "restored"}:
        raise ArchiveError(f"unknown archive state {state!r}")
    for entry in manifest["entries"]:
        _verify_entry_copies(entry, legacy_root, data_dir, archive_root)
        source, _destination, _archived = _entry_paths(entry, legacy_root, data_dir, archive_root)
        if state in {"prepared", "restored"} and not source.is_file():
            raise ArchiveError(f"legacy source is missing in {state} state: {source}")
        if state == "finalized" and source.exists():
            raise ArchiveError(f"legacy source remains after finalization: {source}")
    return manifest


def _print_summary(command: str, manifest: dict[str, Any], *, apply: bool) -> None:
    payload = {
        "command": command,
        "applied": apply,
        "state": manifest["state"],
        "files": len(manifest["entries"]),
        "series_files": sum(entry["category"] == "series" for entry in manifest["entries"]),
        "reference_files": sum(entry["category"] == "reference" for entry in manifest["entries"]),
        "archive_only_files": sum(entry["category"] == "archive" for entry in manifest["entries"]),
        "unprocessed": manifest["unprocessed"],
        "manifest": str(Path(manifest["archive_root"]) / MANIFEST_NAME),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _add_roots(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--project-root", required=True, help="absolute qbw application root")
    parser.add_argument("--legacy-root", required=True, help="absolute amv_bt root (nested or sibling)")
    parser.add_argument("--data-dir", required=True, help="absolute effective settings.paths.data_dir")
    parser.add_argument("--archive-root", required=True, help="absolute external archive directory")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("prepare", "finalize", "restore", "verify"):
        subparser = commands.add_parser(command)
        _add_roots(subparser)
        if command in {"prepare", "finalize", "restore"}:
            subparser.add_argument("--apply", action="store_true", help="perform the planned copy or removal")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        project_root, legacy_root, data_dir, archive_root = _roots(args)
        if args.command == "prepare":
            manifest = _prepare(
                project_root, legacy_root, data_dir, archive_root, apply=args.apply
            )
        elif args.command == "finalize":
            manifest = _finalize(
                project_root, legacy_root, data_dir, archive_root, apply=args.apply
            )
        elif args.command == "restore":
            manifest = _restore(
                project_root, legacy_root, data_dir, archive_root, apply=args.apply
            )
        else:
            manifest = _verify(project_root, legacy_root, data_dir, archive_root)
        _print_summary(args.command, manifest, apply=bool(getattr(args, "apply", False)))
        return 0
    except (ArchiveError, OSError, ValueError, TypeError) as exc:
        print(f"archive_amv_data: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
