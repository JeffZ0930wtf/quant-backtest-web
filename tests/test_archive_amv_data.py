from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ARCHIVER_PATH = PROJECT_ROOT / "scripts" / "operations" / "archive_amv_data.py"


def _load_archiver():
    spec = importlib.util.spec_from_file_location("qbw_test_archive_amv_data", ARCHIVER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _stage_fixture(tmp_path: Path, module):
    project_root = tmp_path / "qbw"
    legacy_root = project_root / "amv_bt"
    data_dir = project_root / "data"
    archive_root = tmp_path / "private" / "archive" / "amv-data"
    legacy_data = legacy_root / "data"
    legacy_data.mkdir(parents=True)
    (legacy_root / ".ts_token").write_bytes(b"must stay in place")
    (legacy_root / "unrelated.txt").write_text("not in the archive scope", encoding="utf-8")
    for name in module.DATA_FILE_ALLOWLIST:
        (legacy_data / name).write_bytes(f"fixture:{name}".encode())
    for directory in module.BACKUP_DIR_ALLOWLIST:
        backup_dir = legacy_data / directory
        backup_dir.mkdir()
        for name in module.BACKUP_FILE_ALLOWLIST:
            (backup_dir / name).write_bytes(f"{directory}/{name}".encode())
    (legacy_data / "unlisted.csv").write_text("leave this file alone", encoding="utf-8")
    return project_root, legacy_root, data_dir, archive_root


def _args(command: str, project_root: Path, legacy_root: Path, data_dir: Path, archive_root: Path) -> list[str]:
    return [
        command,
        "--project-root", str(project_root),
        "--legacy-root", str(legacy_root),
        "--data-dir", str(data_dir),
        "--archive-root", str(archive_root),
    ]


def test_archive_prepare_finalize_restore_and_refinalize_preserve_the_allowlist(
    tmp_path: Path, capsys
) -> None:
    module = _load_archiver()
    project_root, legacy_root, data_dir, archive_root = _stage_fixture(tmp_path, module)
    command = _args("prepare", project_root, legacy_root, data_dir, archive_root)

    assert module.main(command) == 0
    assert not (data_dir / "series" / "amv").exists()
    assert not archive_root.exists()

    assert module.main([*command, "--apply"]) == 0
    manifest = json.loads((archive_root / module.MANIFEST_NAME).read_text(encoding="utf-8"))
    assert manifest["state"] == "prepared"
    assert len(manifest["entries"]) == 67
    assert manifest["unprocessed"] == ["data/unlisted.csv"]
    assert (data_dir / "series" / "amv" / "amv_partial.npy").read_bytes() == b"fixture:amv_partial.npy"
    assert (data_dir / "series" / "amv" / "calendar.json").read_bytes() == b"fixture:calendar.json"
    assert (data_dir / "reference" / "amv" / "idx2000.csv").read_bytes() == b"fixture:idx2000.csv"
    assert not (data_dir / "reference" / "amv" / "amv_ts.csv").exists()
    assert (archive_root / "files" / "amv_bt" / "data" / "amv_ts.csv").read_bytes() == b"fixture:amv_ts.csv"
    assert (legacy_root / ".ts_token").read_bytes() == b"must stay in place"
    assert module.main(_args("verify", project_root, legacy_root, data_dir, archive_root)) == 0

    finalize_args = _args("finalize", project_root, legacy_root, data_dir, archive_root)
    assert module.main([*finalize_args, "--apply"]) == 0
    assert not (legacy_root / "data" / "amv_partial.npy").exists()
    assert (legacy_root / "data" / "unlisted.csv").exists()
    assert (legacy_root / ".ts_token").read_bytes() == b"must stay in place"
    assert json.loads((archive_root / module.MANIFEST_NAME).read_text(encoding="utf-8"))["state"] == "finalized"
    assert module.main(_args("verify", project_root, legacy_root, data_dir, archive_root)) == 0

    restore_args = _args("restore", project_root, legacy_root, data_dir, archive_root)
    assert module.main([*restore_args, "--apply"]) == 0
    assert (legacy_root / "data" / "amv_partial.npy").read_bytes() == b"fixture:amv_partial.npy"
    assert (legacy_root / "data" / module.BACKUP_DIR_ALLOWLIST[0] / "calendar.json").read_bytes() == (
        f"{module.BACKUP_DIR_ALLOWLIST[0]}/calendar.json".encode()
    )
    assert json.loads((archive_root / module.MANIFEST_NAME).read_text(encoding="utf-8"))["state"] == "restored"
    assert module.main(_args("verify", project_root, legacy_root, data_dir, archive_root)) == 0

    assert module.main([*finalize_args, "--apply"]) == 0
    assert not (legacy_root / "data" / "amv_partial.npy").exists()
    assert (legacy_root / "data" / "unlisted.csv").exists()
    assert json.loads((archive_root / module.MANIFEST_NAME).read_text(encoding="utf-8"))["state"] == "finalized"
    assert module.main(_args("verify", project_root, legacy_root, data_dir, archive_root)) == 0


def test_archive_prepare_refuses_conflicting_destination_without_partial_copy(tmp_path: Path, capsys) -> None:
    module = _load_archiver()
    project_root, legacy_root, data_dir, archive_root = _stage_fixture(tmp_path, module)
    conflict = data_dir / "series" / "amv" / "amv_partial.npy"
    conflict.parent.mkdir(parents=True)
    conflict.write_bytes(b"newer different data")

    result = module.main([*_args("prepare", project_root, legacy_root, data_dir, archive_root), "--apply"])

    assert result == 2
    assert not (data_dir / "series" / "amv" / "calendar.json").exists()
    assert not (data_dir / "reference" / "amv").exists()
    assert not archive_root.exists()


def test_archive_finalize_keeps_and_reports_files_added_after_prepare(tmp_path: Path) -> None:
    module = _load_archiver()
    project_root, legacy_root, data_dir, archive_root = _stage_fixture(tmp_path, module)
    prepare = _args("prepare", project_root, legacy_root, data_dir, archive_root)
    assert module.main([*prepare, "--apply"]) == 0
    new_file = legacy_root / "data" / "new-input.csv"
    new_file.write_text("arrived after manifest capture", encoding="utf-8")

    finalize = _args("finalize", project_root, legacy_root, data_dir, archive_root)
    assert module.main([*finalize, "--apply"]) == 0

    manifest = json.loads((archive_root / module.MANIFEST_NAME).read_text(encoding="utf-8"))
    assert manifest["unprocessed"] == ["data/new-input.csv", "data/unlisted.csv"]
    assert new_file.read_text(encoding="utf-8") == "arrived after manifest capture"


def test_archive_refuses_a_symlinked_legacy_data_directory(tmp_path: Path) -> None:
    module = _load_archiver()
    project_root, legacy_root, data_dir, archive_root = _stage_fixture(tmp_path, module)
    legacy_data = legacy_root / "data"
    external_data = tmp_path / "external-data"
    legacy_data.rename(external_data)
    legacy_data.symlink_to(external_data, target_is_directory=True)

    result = module.main(_args("prepare", project_root, legacy_root, data_dir, archive_root))

    assert result == 2
    assert not archive_root.exists()


def test_archive_refuses_a_symlinked_backup_parent_during_prepare(tmp_path: Path) -> None:
    module = _load_archiver()
    project_root, legacy_root, data_dir, archive_root = _stage_fixture(tmp_path, module)
    backup_dir = legacy_root / "data" / module.BACKUP_DIR_ALLOWLIST[0]
    external_backup = tmp_path / "external-backup"
    backup_dir.rename(external_backup)
    backup_dir.symlink_to(external_backup, target_is_directory=True)

    result = module.main(_args("prepare", project_root, legacy_root, data_dir, archive_root))

    assert result == 2
    assert not archive_root.exists()
    assert (external_backup / "amv_partial.npy").exists()


def test_archive_refuses_a_symlinked_backup_parent_during_finalize(tmp_path: Path) -> None:
    module = _load_archiver()
    project_root, legacy_root, data_dir, archive_root = _stage_fixture(tmp_path, module)
    prepare = _args("prepare", project_root, legacy_root, data_dir, archive_root)
    assert module.main([*prepare, "--apply"]) == 0
    backup_dir = legacy_root / "data" / module.BACKUP_DIR_ALLOWLIST[0]
    external_backup = tmp_path / "external-backup"
    backup_dir.rename(external_backup)
    backup_dir.symlink_to(external_backup, target_is_directory=True)

    finalize = _args("finalize", project_root, legacy_root, data_dir, archive_root)
    result = module.main([*finalize, "--apply"])

    assert result == 2
    assert (external_backup / "amv_partial.npy").exists()
    assert (legacy_root / "data" / "amv_partial.npy").exists()
    assert json.loads((archive_root / module.MANIFEST_NAME).read_text(encoding="utf-8"))["state"] == "prepared"


def test_archive_finalize_leaves_unlisted_empty_directories_untouched(tmp_path: Path) -> None:
    module = _load_archiver()
    project_root, legacy_root, data_dir, archive_root = _stage_fixture(tmp_path, module)
    prepare = _args("prepare", project_root, legacy_root, data_dir, archive_root)
    assert module.main([*prepare, "--apply"]) == 0
    top_level_unknown = legacy_root / "data" / "unlisted-empty"
    backup_unknown = legacy_root / "data" / module.BACKUP_DIR_ALLOWLIST[0] / "unlisted-empty"
    top_level_unknown.mkdir()
    backup_unknown.mkdir()

    finalize = _args("finalize", project_root, legacy_root, data_dir, archive_root)
    assert module.main([*finalize, "--apply"]) == 0

    assert top_level_unknown.is_dir()
    assert backup_unknown.is_dir()
    manifest = json.loads((archive_root / module.MANIFEST_NAME).read_text(encoding="utf-8"))
    assert set(manifest["unprocessed"]) == {
        "data/_bak_amv_extend_20261207_114848/unlisted-empty",
        "data/unlisted-empty",
        "data/unlisted.csv",
    }
