"""Behavioral tests for the protected source release helper."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import stat
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.operations import source_release  # noqa: E402


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class SourceReleaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.scratch = tempfile.TemporaryDirectory(prefix="source-release-test-", dir=REPO_ROOT)
        self.scratch_path = Path(self.scratch.name).resolve()
        self.assertTrue(self.scratch_path.is_relative_to(REPO_ROOT.resolve()))
        self.root = self.scratch_path / "project"
        self.root.mkdir()
        self.journal = self.scratch_path / "journal"
        self.before_manifest = self.scratch_path / "before.json"
        self.after_manifest = self.scratch_path / "after.json"
        self.before_package = self.scratch_path / "before.tar.gz"
        self.after_package = self.scratch_path / "after.tar.gz"

    def tearDown(self) -> None:
        self.scratch.cleanup()

    def write_manifest(self, path: Path, files: dict[str, tuple[bytes, int]], commit: str) -> None:
        payload = {
            "version": 1,
            "files": [
                {"path": name, "sha256": sha256(data), "mode": mode}
                for name, (data, mode) in files.items()
            ],
            "source_commit": commit,
        }
        path.write_text(json.dumps(payload), encoding="utf-8")

    def write_package(self, path: Path, files: dict[str, tuple[bytes, int]], extra: list[tuple[str, bytes]] | None = None) -> None:
        with tarfile.open(path, "w:gz") as archive:
            for name, (data, mode) in files.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                info.mode = mode
                archive.addfile(info, io.BytesIO(data))
            for name, data in extra or []:
                info = tarfile.TarInfo(name)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))

    def prepare_pair(self) -> tuple[dict[str, tuple[bytes, int]], dict[str, tuple[bytes, int]]]:
        before = {
            "app/old.py": (b"old source\n", 0o640),
            "app/shared.py": (b"shared v1\n", 0o644),
        }
        after = {
            "app/new.py": (b"new source\n", 0o600),
            "app/shared.py": (b"shared v2\n", 0o644),
        }
        for name, (data, mode) in before.items():
            path = self.root.joinpath(*name.split("/"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(mode)
        self.write_manifest(self.before_manifest, before, "before-commit")
        self.write_manifest(self.after_manifest, after, "after-commit")
        self.write_package(self.before_package, before)
        self.write_package(self.after_package, after)
        return before, after

    def invoke(self, *args: str) -> tuple[int, str, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                result = source_release.main(list(args))
            except SystemExit as exc:
                result = int(exc.code or 0)
        return result, stdout.getvalue(), stderr.getvalue()

    def assert_mode(self, path: Path, expected: int) -> None:
        actual = stat.S_IMODE(path.stat().st_mode)
        if os.name == "nt":
            self.assertEqual(bool(actual & 0o222), bool(expected & 0o222))
        else:
            self.assertEqual(actual, expected)

    def switch_args(self, current: Path, target: Path, package: Path, journal: Path | None = None) -> tuple[str, ...]:
        return (
            "switch", "--root", str(self.root),
            "--current-manifest", str(current),
            "--target-manifest", str(target),
            "--package", str(package),
            "--journal", str(journal or self.journal),
        )

    def recover_args(self, journal: Path | None = None, apply: bool = False) -> tuple[str, ...]:
        args = ("recover", "--root", str(self.root), "--journal", str(journal or self.journal))
        return (*args, "--apply") if apply else args

    def prepare_interrupted_switch(self) -> tuple[dict[str, tuple[bytes, int]], dict[str, tuple[bytes, int]]]:
        before, after = self.prepare_pair()
        result, _, stderr = self.invoke(
            *self.switch_args(self.before_manifest, self.after_manifest, self.after_package), "--apply"
        )
        self.assertEqual(result, 0, stderr)
        record_path = self.journal / "journal.json"
        record = json.loads(record_path.read_text(encoding="utf-8"))
        record["result"] = "preparing"
        record["completed_actions"] = [
            {"path": "app/old.py", "action": "remove-before-write"},
            {"path": "app/shared.py", "action": "remove-before-write"},
            {"path": "app/new.py", "action": "write"},
        ]
        record_path.write_text(json.dumps(record), encoding="utf-8")
        # This models termination after removals and the first target write.
        (self.root / "app" / "shared.py").unlink()
        return before, after

    def prepare_strategy_pair(self) -> tuple[dict[str, tuple[bytes, int]], dict[str, tuple[bytes, int]]]:
        before = {
            "strategies/amv_v5_portfolio_a27767.py": (b"amv before\n", 0o640),
            "strategies/b1_hold.py": (b"hold before\n", 0o640),
            "strategies/my_strategy.py": (b"strategy before\n", 0o600),
        }
        after = {
            "strategies/amv_v5_portfolio_a27767.py": (b"amv after\n", 0o640),
            "strategies/b1-gate-v5.py": (b"gate after\n", 0o600),
        }
        for name, (data, mode) in before.items():
            path = self.root.joinpath(*name.split("/"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(mode)
        self.write_manifest(self.before_manifest, before, "single-engine-before")
        self.write_manifest(self.after_manifest, after, "single-engine-after")
        self.write_package(self.before_package, before)
        self.write_package(self.after_package, after)
        return before, after

    def prepare_current_strategy_pair(self) -> tuple[dict[str, tuple[bytes, int]], dict[str, tuple[bytes, int]]]:
        before = {
            "strategies/0AMV_multidx.py": (b"0AMV before\n", 0o640),
            "strategies/b1-gate-v5.py": (b"B1 before\n", 0o600),
        }
        after = {
            "strategies/0AMV_multidx.py": (b"0AMV after\n", 0o640),
            "strategies/b1-gate-v5.py": (b"B1 after\n", 0o600),
        }
        for name, (data, mode) in before.items():
            path = self.root.joinpath(*name.split("/"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(mode)
        self.write_manifest(self.before_manifest, before, "current-strategies-before")
        self.write_manifest(self.after_manifest, after, "current-strategies-after")
        self.write_package(self.before_package, before)
        self.write_package(self.after_package, after)
        return before, after

    def test_four_known_strategies_switch_forward_and_reverse_without_touching_user_files(self) -> None:
        before, after = self.prepare_strategy_pair()
        sentinels = {
            "strategies/user-created.py": (b"user source\n", 0o640),
            "strategies/.qbw/snapshots/my_strategy/0001.py": (b"user snapshot\n", 0o600),
            "data/market.parquet": (b"market bytes\n", 0o640),
            "results/signals/latest.json": (b"signal bytes\n", 0o600),
        }
        for name, (data, mode) in sentinels.items():
            path = self.root.joinpath(*name.split("/"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(mode)

        result, _, stderr = self.invoke(
            *self.switch_args(self.before_manifest, self.after_manifest, self.after_package), "--apply"
        )
        self.assertEqual(result, 0, stderr)
        for name, (data, mode) in after.items():
            path = self.root.joinpath(*name.split("/"))
            self.assertEqual(path.read_bytes(), data)
            self.assert_mode(path, mode)
        self.assertFalse(self.root.joinpath(*"strategies/b1_hold.py".split("/")).exists())
        self.assertFalse(self.root.joinpath(*"strategies/my_strategy.py".split("/")).exists())

        for name, (data, mode) in sentinels.items():
            path = self.root.joinpath(*name.split("/"))
            self.assertEqual(path.read_bytes(), data)
            self.assert_mode(path, mode)

        reverse_journal = self.scratch_path / "reverse-strategies-journal"
        result, _, stderr = self.invoke(
            *self.switch_args(self.after_manifest, self.before_manifest, self.before_package, reverse_journal),
            "--apply",
        )
        self.assertEqual(result, 0, stderr)
        for name, (data, mode) in before.items():
            path = self.root.joinpath(*name.split("/"))
            self.assertEqual(path.read_bytes(), data)
            self.assert_mode(path, mode)
        self.assertFalse(self.root.joinpath(*"strategies/b1-gate-v5.py".split("/")).exists())
        for name, (data, mode) in sentinels.items():
            path = self.root.joinpath(*name.split("/"))
            self.assertEqual(path.read_bytes(), data)
            self.assert_mode(path, mode)

    def test_new_component_paths_are_not_tied_to_specific_file_names(self) -> None:
        for name in ("strategies/blocks/market.py", "strategies/blocks/market/another_model.py",
                     "strategies/blocks/portfolio/entry/custom.py", "strategies/blocks/selection/__init__.py"):
            with self.subTest(path=name):
                self.assertEqual(source_release._validate_manifest_path(name), name)

    def test_unknown_nested_and_qbw_strategy_paths_are_rejected(self) -> None:
        for name in (
            "strategies/user-created.py",
            "strategies/nested/custom.py",
            "strategies/blocks/selection/user.json",
            "strategies/blocks/.hidden/secret.py",
            "strategies/blocks/portfolio/test.py.bak",
            "strategies/.qbw/snapshots/user-rule.json",
        ):
            with self.subTest(path=name):
                manifest = self.scratch_path / "unknown-strategy.json"
                self.write_manifest(manifest, {name: (b"source", 0o640)}, "unknown")
                result, _, stderr = self.invoke(
                    "verify", "--root", str(self.root), "--manifest", str(manifest)
                )
                self.assertEqual(result, 2)
                self.assertIn("protected", stderr.lower())

    def test_current_0amv_strategy_switch_and_rollback_preserve_runtime_environment(self) -> None:
        before, after = self.prepare_current_strategy_pair()
        runtime_config = self.root / "config" / "engine_environment.json"
        runtime_config.parent.mkdir(parents=True)
        runtime_config.write_bytes(b'{"operator":"owned runtime settings"}\n')

        result, _, stderr = self.invoke(
            *self.switch_args(self.before_manifest, self.after_manifest, self.after_package), "--apply"
        )
        self.assertEqual(result, 0, stderr)
        for name, (data, mode) in after.items():
            path = self.root.joinpath(*name.split("/"))
            self.assertEqual(path.read_bytes(), data)
            self.assert_mode(path, mode)
        self.assertEqual(runtime_config.read_bytes(), b'{"operator":"owned runtime settings"}\n')

        result, _, stderr = self.invoke(
            *self.switch_args(
                self.after_manifest,
                self.before_manifest,
                self.before_package,
                self.scratch_path / "current-strategy-rollback-journal",
            ),
            "--apply",
        )
        self.assertEqual(result, 0, stderr)
        for name, (data, mode) in before.items():
            path = self.root.joinpath(*name.split("/"))
            self.assertEqual(path.read_bytes(), data)
            self.assert_mode(path, mode)
        self.assertEqual(runtime_config.read_bytes(), b'{"operator":"owned runtime settings"}\n')

    def test_runtime_engine_environment_configuration_is_protected(self) -> None:
        config_path = "config/engine_environment.json"
        manifest = self.scratch_path / "runtime-environment.json"
        self.write_manifest(manifest, {config_path: (b'{"cost":{}}', 0o600)}, "runtime-config")

        result, _, stderr = self.invoke("verify", "--root", str(self.root), "--manifest", str(manifest))
        self.assertEqual(result, 2)
        self.assertIn("protected", stderr.lower())

    def test_modified_amv_strategy_is_rejected_before_forward_switch(self) -> None:
        before, _ = self.prepare_strategy_pair()
        edited = self.root / "strategies" / "amv_v5_portfolio_a27767.py"
        edited.write_bytes(b"operator edit\n")
        edited.chmod(before["strategies/amv_v5_portfolio_a27767.py"][1])

        result, _, stderr = self.invoke(
            *self.switch_args(self.before_manifest, self.after_manifest, self.after_package), "--apply"
        )
        self.assertEqual(result, 2)
        self.assertIn("hash", stderr.lower())
        self.assertEqual(edited.read_bytes(), b"operator edit\n")
        for name, (data, _) in before.items():
            if name != "strategies/amv_v5_portfolio_a27767.py":
                self.assertEqual(self.root.joinpath(*name.split("/")).read_bytes(), data)
        self.assertFalse(self.root.joinpath(*"strategies/b1-gate-v5.py".split("/")).exists())
        self.assertFalse(self.journal.exists())

    def test_recovery_restores_only_an_interrupted_strategy_switch(self) -> None:
        before, after = self.prepare_strategy_pair()
        result, _, stderr = self.invoke(
            *self.switch_args(self.before_manifest, self.after_manifest, self.after_package), "--apply"
        )
        self.assertEqual(result, 0, stderr)

        result, _, stderr = self.invoke(*self.recover_args(apply=True))
        self.assertEqual(result, 2)
        self.assertIn("not recoverable", stderr.lower())
        applied_record = json.loads((self.journal / "journal.json").read_text(encoding="utf-8"))
        self.assertEqual(applied_record["result"], "applied")

        record_path = self.journal / "journal.json"
        record = json.loads(record_path.read_text(encoding="utf-8"))
        record["result"] = "preparing"
        record_path.write_text(json.dumps(record), encoding="utf-8")
        for name in before:
            path = self.root.joinpath(*name.split("/"))
            if path.exists():
                path.unlink()
        interrupted_amv = self.root / "strategies" / "amv_v5_portfolio_a27767.py"
        interrupted_amv.write_bytes(after["strategies/amv_v5_portfolio_a27767.py"][0])
        interrupted_amv.chmod(after["strategies/amv_v5_portfolio_a27767.py"][1])

        result, stdout, stderr = self.invoke(*self.recover_args(apply=True))
        self.assertEqual(result, 0, stderr)
        self.assertIn("RECOVERED", stdout)
        for name, (data, mode) in before.items():
            path = self.root.joinpath(*name.split("/"))
            self.assertEqual(path.read_bytes(), data)
            self.assert_mode(path, mode)
        self.assertFalse(self.root.joinpath(*"strategies/b1-gate-v5.py".split("/")).exists())
        recovered_record = json.loads(record_path.read_text(encoding="utf-8"))
        self.assertEqual(recovered_record["result"], "recovered")

    def test_verify_checks_manifest_hashes(self) -> None:
        before, _ = self.prepare_pair()
        result, stdout, stderr = self.invoke(
            "verify", "--root", str(self.root), "--manifest", str(self.before_manifest)
        )
        self.assertEqual(result, 0, stderr)
        self.assertIn("files=2", stdout)
        self.assertIn(sha256(self.before_manifest.read_bytes()), stdout)

        changed = self.root / "app" / "old.py"
        changed.write_bytes(before["app/old.py"][0] + b"edited")
        result, _, stderr = self.invoke(
            "verify", "--root", str(self.root), "--manifest", str(self.before_manifest)
        )
        self.assertEqual(result, 2)
        self.assertIn("hash", stderr.lower())

    def test_switch_dry_run_does_not_write_or_create_journal(self) -> None:
        before, _ = self.prepare_pair()
        result, stdout, stderr = self.invoke(*self.switch_args(self.before_manifest, self.after_manifest, self.after_package))
        self.assertEqual(result, 0, stderr)
        self.assertIn("replaced=1", stdout)
        self.assertIn("added=1", stdout)
        self.assertIn("removed=1", stdout)
        self.assertEqual((self.root / "app" / "old.py").read_bytes(), before["app/old.py"][0])
        self.assertFalse((self.root / "app" / "new.py").exists())
        self.assertFalse(self.journal.exists())

    def test_switch_and_reverse_restore_source_without_touching_runtime_sentinels(self) -> None:
        before, after = self.prepare_pair()
        result, _, stderr = self.invoke(*self.switch_args(self.before_manifest, self.after_manifest, self.after_package), "--apply")
        self.assertEqual(result, 0, stderr)
        self.assertFalse((self.root / "app" / "old.py").exists())
        self.assertEqual((self.root / "app" / "new.py").read_bytes(), after["app/new.py"][0])
        self.assertEqual((self.root / "app" / "shared.py").read_bytes(), after["app/shared.py"][0])
        self.assert_mode(self.root / "app" / "new.py", after["app/new.py"][1])

        results_sentinel = self.root / "results" / "after-release.json"
        strategy_sentinel = self.root / "strategies" / "user-rule.py"
        database_sentinel = self.root / "db" / "app.sqlite"
        results_sentinel.parent.mkdir(parents=True)
        strategy_sentinel.parent.mkdir(parents=True)
        database_sentinel.parent.mkdir(parents=True)
        results_sentinel.write_bytes(b"new runtime result")
        strategy_sentinel.write_bytes(b"user-owned strategy")
        database_sentinel.write_bytes(b"runtime database")

        result, _, stderr = self.invoke(
            *self.switch_args(self.after_manifest, self.before_manifest, self.before_package,
                              self.scratch_path / "reverse-journal"), "--apply"
        )
        self.assertEqual(result, 0, stderr)
        for name, (data, mode) in before.items():
            restored = self.root.joinpath(*name.split("/"))
            self.assertEqual(restored.read_bytes(), data)
            self.assert_mode(restored, mode)
        self.assertFalse((self.root / "app" / "new.py").exists())
        self.assertEqual(results_sentinel.read_bytes(), b"new runtime result")
        self.assertEqual(strategy_sentinel.read_bytes(), b"user-owned strategy")
        self.assertEqual(database_sentinel.read_bytes(), b"runtime database")

    def test_modified_current_source_is_rejected_before_any_change(self) -> None:
        self.prepare_pair()
        (self.root / "app" / "shared.py").write_bytes(b"hand edited")
        result, _, stderr = self.invoke(*self.switch_args(self.before_manifest, self.after_manifest, self.after_package), "--apply")
        self.assertEqual(result, 2)
        self.assertIn("hash", stderr.lower())
        self.assertEqual((self.root / "app" / "old.py").read_bytes(), b"old source\n")
        self.assertFalse((self.root / "app" / "new.py").exists())
        self.assertFalse(self.journal.exists())

    def test_existing_journal_is_not_overwritten(self) -> None:
        self.prepare_pair()
        self.journal.mkdir()
        marker = self.journal / "keep.txt"
        marker.write_text("operator journal", encoding="utf-8")
        result, _, stderr = self.invoke(
            *self.switch_args(self.before_manifest, self.after_manifest, self.after_package), "--apply"
        )
        self.assertEqual(result, 2)
        self.assertIn("already exists", stderr.lower())
        self.assertEqual(marker.read_text(encoding="utf-8"), "operator journal")
        self.assertEqual((self.root / "app" / "old.py").read_bytes(), b"old source\n")


    def test_bad_package_hash_or_member_set_is_rejected_before_any_change(self) -> None:
        before, after = self.prepare_pair()
        bad_content = dict(after)
        bad_content["app/new.py"] = (b"tampered", after["app/new.py"][1])
        self.write_package(self.after_package, bad_content)
        result, _, stderr = self.invoke(*self.switch_args(self.before_manifest, self.after_manifest, self.after_package), "--apply")
        self.assertEqual(result, 2)
        self.assertIn("hash", stderr.lower())
        self.assertEqual((self.root / "app" / "old.py").read_bytes(), before["app/old.py"][0])
        self.assertFalse(self.journal.exists())

        self.write_package(self.after_package, after, extra=[("unexpected.py", b"extra")])
        result, _, stderr = self.invoke(*self.switch_args(self.before_manifest, self.after_manifest, self.after_package), "--apply")
        self.assertEqual(result, 2)
        self.assertIn("member", stderr.lower())
        self.assertFalse(self.journal.exists())

        self.write_package(self.after_package, after, extra=[("../outside.py", b"escape")])
        result, _, stderr = self.invoke(*self.switch_args(self.before_manifest, self.after_manifest, self.after_package), "--apply")
        self.assertEqual(result, 2)
        self.assertIn("component", stderr.lower())
        self.assertFalse(self.journal.exists())

    def test_protected_paths_and_symlink_escapes_are_rejected(self) -> None:
        forbidden = [".git/config", ".env", "config/secrets.json", "config/settings.toml", "db/app.sqlite",
                     "data/market.parquet",
                     "results/run.json", "logs/app.log", "strategies/user.py", "cache/index.bin",
                     "amv_bt/data/reference.csv", "amv_bt/.ts_token", "amv_bt/ts_probe.py"]
        for name in forbidden:
            with self.subTest(path=name):
                manifest = self.scratch_path / "forbidden.json"
                self.write_manifest(manifest, {name: (b"source", 0o644)}, "commit")
                result, _, stderr = self.invoke("verify", "--root", str(self.root), "--manifest", str(manifest))
                self.assertEqual(result, 2)
                self.assertIn("protected", stderr.lower())

        allowed = self.scratch_path / "allowed.json"
        allowed_source = {"app/data/reader.py": (b"valid source", 0o644),
                          "config/settings.example.toml": (b"[safe]\n", 0o644),
                          ".env.example": (b"TEMPLATE=true\n", 0o644)}
        for name, (data, mode) in allowed_source.items():
            target = self.root.joinpath(*name.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            target.chmod(mode)
        self.write_manifest(allowed, allowed_source, "commit")
        result, _, stderr = self.invoke("verify", "--root", str(self.root), "--manifest", str(allowed))
        self.assertEqual(result, 0, stderr)

        outside = self.scratch_path / "outside"
        outside.mkdir()
        try:
            os.symlink(outside, self.root / "linked", target_is_directory=True)
        except (OSError, NotImplementedError):
            # Managed Windows may prohibit creating links. Exercise the same
            # path guard while preserving the workspace's security settings.
            real_is_symlink = Path.is_symlink

            def simulated_link(path: Path) -> bool:
                return path == self.root / "linked" or real_is_symlink(path)

            with mock.patch.object(Path, "is_symlink", simulated_link):
                link_manifest = self.scratch_path / "link.json"
                self.write_manifest(link_manifest, {"linked/escape.py": (b"source", 0o644)}, "commit")
                result, _, stderr = self.invoke("verify", "--root", str(self.root), "--manifest", str(link_manifest))
                self.assertEqual(result, 2)
                self.assertIn("symbolic", stderr.lower())
            return
        link_manifest = self.scratch_path / "link.json"
        self.write_manifest(link_manifest, {"linked/escape.py": (b"source", 0o644)}, "commit")
        result, _, stderr = self.invoke("verify", "--root", str(self.root), "--manifest", str(link_manifest))
        self.assertEqual(result, 2)
        self.assertIn("symbolic", stderr.lower())

    def test_unknown_existing_target_file_is_never_overwritten(self) -> None:
        self.prepare_pair()
        unexpected = self.root / "app" / "new.py"
        unexpected.write_bytes(b"operator file")
        result, _, stderr = self.invoke(*self.switch_args(self.before_manifest, self.after_manifest, self.after_package), "--apply")
        self.assertEqual(result, 2)
        self.assertIn("exists", stderr.lower())
        self.assertEqual(unexpected.read_bytes(), b"operator file")
        self.assertFalse(self.journal.exists())

    def test_mid_write_failure_restores_changed_source_from_journal(self) -> None:
        before, after = self.prepare_pair()
        original_writer = source_release._write_atomically

        def interrupt_after_added_file_replace(path: Path, data: bytes, mode: int) -> None:
            original_writer(path, data, mode)
            if path.name == "new.py":
                raise KeyboardInterrupt("injected user interrupt after atomic replace")

        with mock.patch.object(source_release, "_write_atomically", side_effect=interrupt_after_added_file_replace):
            result, _, stderr = self.invoke(
                *self.switch_args(self.before_manifest, self.after_manifest, self.after_package), "--apply"
            )
        self.assertEqual(result, 2)
        for name, (data, _) in before.items():
            restored = self.root.joinpath(*name.split("/"))
            self.assertTrue(restored.is_file(), name)
            self.assertEqual(restored.read_bytes(), data)
        self.assertFalse((self.root / "app" / "new.py").exists())
        self.assertTrue(self.journal.is_dir())
        record = json.loads((self.journal / "journal.json").read_text(encoding="utf-8"))
        self.assertEqual(record["result"], "rolled_back")
        self.assertEqual(record["before_manifest_sha256"], sha256(self.before_manifest.read_bytes()))
        self.assertEqual(record["after_manifest_sha256"], sha256(self.after_manifest.read_bytes()))

    def test_unlink_interrupt_after_removal_is_rolled_back(self) -> None:
        before, _ = self.prepare_pair()
        original_unlink = Path.unlink

        def interrupt_after_shared_unlink(path: Path, *args: object, **kwargs: object) -> None:
            original_unlink(path, *args, **kwargs)
            if path == self.root / "app" / "shared.py":
                raise KeyboardInterrupt("injected after unlink, before journal progress")

        with mock.patch.object(Path, "unlink", interrupt_after_shared_unlink):
            result, _, stderr = self.invoke(
                *self.switch_args(self.before_manifest, self.after_manifest, self.after_package), "--apply"
            )
        self.assertEqual(result, 2)
        for name, (data, _) in before.items():
            self.assertEqual(self.root.joinpath(*name.split("/")).read_bytes(), data)
        self.assertFalse((self.root / "app" / "new.py").exists())
        record = json.loads((self.journal / "journal.json").read_text(encoding="utf-8"))
        self.assertEqual(record["result"], "rolled_back")

    def test_recover_restores_interrupted_mixed_state_and_preserves_runtime_sentinels(self) -> None:
        before, after = self.prepare_interrupted_switch()
        self.assertFalse((self.root / "app" / "old.py").exists())
        self.assertFalse((self.root / "app" / "shared.py").exists())
        self.assertEqual((self.root / "app" / "new.py").read_bytes(), after["app/new.py"][0])

        results_sentinel = self.root / "results" / "after-crash.json"
        strategy_sentinel = self.root / "strategies" / "user-rule.py"
        database_sentinel = self.root / "db" / "app.sqlite"
        results_sentinel.parent.mkdir(parents=True)
        strategy_sentinel.parent.mkdir(parents=True)
        database_sentinel.parent.mkdir(parents=True)
        results_sentinel.write_bytes(b"result after interruption")
        strategy_sentinel.write_bytes(b"user strategy after interruption")
        database_sentinel.write_bytes(b"database after interruption")

        result, stdout, stderr = self.invoke(*self.recover_args())
        self.assertEqual(result, 0, stderr)
        self.assertIn("DRY_RUN", stdout)
        self.assertFalse((self.root / "app" / "shared.py").exists())
        self.assertTrue((self.root / "app" / "new.py").is_file())

        result, stdout, stderr = self.invoke(*self.recover_args(apply=True))
        self.assertEqual(result, 0, stderr)
        self.assertIn("RECOVERED", stdout)
        for name, (data, mode) in before.items():
            restored = self.root.joinpath(*name.split("/"))
            self.assertEqual(restored.read_bytes(), data)
            self.assert_mode(restored, mode)
        self.assertFalse((self.root / "app" / "new.py").exists())
        self.assertEqual(results_sentinel.read_bytes(), b"result after interruption")
        self.assertEqual(strategy_sentinel.read_bytes(), b"user strategy after interruption")
        self.assertEqual(database_sentinel.read_bytes(), b"database after interruption")
        record = json.loads((self.journal / "journal.json").read_text(encoding="utf-8"))
        self.assertEqual(record["result"], "recovered")
        self.assertEqual(record["root"], str(self.root.resolve()))

    def test_preparation_failed_journal_with_complete_backups_can_recover(self) -> None:
        before, _ = self.prepare_interrupted_switch()
        record_path = self.journal / "journal.json"
        record = json.loads(record_path.read_text(encoding="utf-8"))
        record["result"] = "preparation_failed"
        record_path.write_text(json.dumps(record), encoding="utf-8")
        result, _, stderr = self.invoke(*self.recover_args(apply=True))
        self.assertEqual(result, 0, stderr)
        for name, (data, _) in before.items():
            self.assertEqual(self.root.joinpath(*name.split("/")).read_bytes(), data)
        self.assertFalse((self.root / "app" / "new.py").exists())

    def test_interrupted_recovery_can_be_retried(self) -> None:
        before, _ = self.prepare_interrupted_switch()
        original_writer = source_release._write_atomically

        def fail_old_restore_once(path: Path, data: bytes, mode: int) -> None:
            if path.name == "old.py":
                raise OSError("injected recovery failure")
            original_writer(path, data, mode)

        with mock.patch.object(source_release, "_write_atomically", side_effect=fail_old_restore_once):
            result, _, stderr = self.invoke(*self.recover_args(apply=True))
        self.assertEqual(result, 2)
        self.assertIn("journal", stderr.lower())
        self.assertEqual((self.root / "app" / "shared.py").read_bytes(), before["app/shared.py"][0])
        self.assertFalse((self.root / "app" / "old.py").exists())
        self.assertFalse((self.root / "app" / "new.py").exists())

        result, _, stderr = self.invoke(*self.recover_args(apply=True))
        self.assertEqual(result, 0, stderr)
        for name, (data, _) in before.items():
            self.assertEqual(self.root.joinpath(*name.split("/")).read_bytes(), data)
        self.assertFalse((self.root / "app" / "new.py").exists())

    def test_recover_refuses_foreign_changes_and_corrupt_backups_before_writing(self) -> None:
        _, after = self.prepare_interrupted_switch()
        new_file = self.root / "app" / "new.py"
        new_file.write_bytes(b"operator changed this during interruption")
        result, _, stderr = self.invoke(*self.recover_args(apply=True))
        self.assertEqual(result, 2)
        self.assertIn("unexpected", stderr.lower())
        self.assertFalse((self.root / "app" / "old.py").exists())
        self.assertFalse((self.root / "app" / "shared.py").exists())
        self.assertEqual(new_file.read_bytes(), b"operator changed this during interruption")

        # Restore the expected in-flight add, then corrupt a journal snapshot.
        new_file.write_bytes(b"new source\n")
        new_file.chmod(after["app/new.py"][1])
        backup = self.journal / "before" / "app" / "shared.py"
        backup.write_bytes(b"damaged backup")
        result, _, stderr = self.invoke(*self.recover_args(apply=True))
        self.assertEqual(result, 2)
        self.assertIn("backup", stderr.lower())
        self.assertFalse((self.root / "app" / "old.py").exists())
        self.assertFalse((self.root / "app" / "shared.py").exists())
        self.assertEqual(new_file.read_bytes(), b"new source\n")

    def test_recover_rejects_symlink_escape_before_writing(self) -> None:
        self.prepare_interrupted_switch()
        outside = self.scratch_path / "outside.py"
        outside.write_bytes(b"outside source")
        real_is_symlink = Path.is_symlink
        link_path = self.root / "app" / "shared.py"
        try:
            os.symlink(outside, link_path)
            result, _, stderr = self.invoke(*self.recover_args(apply=True))
        except (OSError, NotImplementedError):
            def simulated_link(path: Path) -> bool:
                return path == link_path or real_is_symlink(path)

            with mock.patch.object(Path, "is_symlink", simulated_link):
                result, _, stderr = self.invoke(*self.recover_args(apply=True))
        self.assertEqual(result, 2)
        self.assertIn("symbolic", stderr.lower())
        self.assertFalse((self.root / "app" / "old.py").exists())
        self.assertEqual((self.root / "app" / "new.py").read_bytes(), b"new source\n")

    def test_rollback_failure_is_reported_and_journal_is_retained(self) -> None:
        self.prepare_pair()

        def always_fail_shared_write(path: Path, data: bytes, mode: int) -> None:
            if path.name == "shared.py":
                raise OSError("injected source and rollback failure")
            original_writer(path, data, mode)

        original_writer = source_release._write_atomically
        with mock.patch.object(source_release, "_write_atomically", side_effect=always_fail_shared_write):
            result, _, stderr = self.invoke(
                *self.switch_args(self.before_manifest, self.after_manifest, self.after_package), "--apply"
            )
        self.assertEqual(result, 2)
        self.assertIn("rollback failed", stderr.lower())
        self.assertIn("journal retained", stderr.lower())
        self.assertTrue((self.journal / "before" / "app" / "shared.py").is_file())
        record = json.loads((self.journal / "journal.json").read_text(encoding="utf-8"))
        self.assertEqual(record["result"], "rollback_failed")


if __name__ == "__main__":
    unittest.main()
