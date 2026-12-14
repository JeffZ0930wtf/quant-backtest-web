from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
import pandas as pd
from types import ModuleType, SimpleNamespace
from unittest.mock import patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _load_module(path: Path, module_name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise AssertionError(f"cannot load module from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _call_from_directory(directory: Path, function) -> object:
    previous_cwd = Path.cwd()
    try:
        os.chdir(directory)
        return function()
    finally:
        os.chdir(previous_cwd)


class ScriptEntrypointTests(unittest.TestCase):
    def test_project_root_locator_ignores_the_calling_working_directory(self) -> None:
        helper = _load_module(
            PROJECT_ROOT / "scripts" / "_project_paths.py",
            "qbw_test_project_paths",
        )
        entrypoint = PROJECT_ROOT / "scripts" / "operations" / "serve.py"
        previous_cwd = Path.cwd()
        with tempfile.TemporaryDirectory() as temp_dir:
            try:
                os.chdir(temp_dir)
                self.assertEqual(helper.project_root_for_script(entrypoint), PROJECT_ROOT)
            finally:
                os.chdir(previous_cwd)

    def test_project_root_locator_reports_missing_project_markers(self) -> None:
        helper = _load_module(
            PROJECT_ROOT / "scripts" / "_project_paths.py",
            "qbw_test_project_paths_missing",
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            candidate = Path(temp_dir) / "scripts" / "unknown.py"
            candidate.parent.mkdir()
            candidate.touch()
            with self.assertRaisesRegex(RuntimeError, "Could not locate project root"):
                helper.project_root_for_script(candidate)

    def test_configured_relative_and_absolute_data_paths_reach_build_universe(self) -> None:
        module = _load_module(
            PROJECT_ROOT / "scripts" / "ingestion" / "build_universe.py",
            "qbw_test_build_universe_paths",
        )
        basic = module.pd.DataFrame({"list_status": ["L"], "ts_code": ["000001.SZ"]})
        captured: list[Path] = []

        def run_with_data_dir(configured_path: Path, argv: list[str]) -> Path:
            settings = SimpleNamespace(paths=SimpleNamespace(data_dir=configured_path))
            with patch.object(module, "get_settings", return_value=settings), patch.object(
                module, "build_client", return_value=object()
            ), patch.object(module, "fetch_stock_basic", return_value=basic), patch.object(
                module, "write_parquet", side_effect=lambda frame, path: captured.append(path)
            ), patch.object(module.sys, "argv", ["build_universe.py", *argv]):
                with tempfile.TemporaryDirectory() as cwd:
                    _call_from_directory(Path(cwd), module.main)
            return captured.pop()

        relative_path = run_with_data_dir(Path("configured-data"), [])
        self.assertEqual(relative_path, PROJECT_ROOT / "configured-data" / "universe" / "stock_basic.parquet")

        with tempfile.TemporaryDirectory() as absolute_dir:
            absolute_root = Path(absolute_dir) / "data"
            absolute_path = run_with_data_dir(absolute_root, [])
        self.assertEqual(absolute_path, absolute_root / "universe" / "stock_basic.parquet")

        cli_relative_path = run_with_data_dir(Path("ignored-config"), ["--data-dir", "cli-relative"])
        self.assertEqual(cli_relative_path, Path("cli-relative") / "universe" / "stock_basic.parquet")

    def test_sync_entrypoints_root_configured_relative_data_paths(self) -> None:
        expected_workflows = {
            "sync_all_a.py": "stock_history",
            "sync_daily_basic.py": "stock_daily_basic_history",
        }

        class FakeSettings:
            def __init__(self, data_dir: Path):
                self.paths = SimpleNamespace(data_dir=data_dir)

            def model_copy(self, deep: bool = True) -> "FakeSettings":
                return FakeSettings(self.paths.data_dir)

        for name, workflow in expected_workflows.items():
            with self.subTest(script=name):
                module = _load_module(
                    PROJECT_ROOT / "scripts" / "ingestion" / name,
                    f"qbw_test_{name[:-3]}",
                )
                configured_dir = PROJECT_ROOT / "configured-data"
                settings = FakeSettings(Path("configured-data"))
                constructed: list[Path] = []
                requests: list[tuple[object, object, object]] = []
                store_token = object()

                def capture_maintenance(settings_arg, request, *, store):
                    requests.append((settings_arg, request, store))
                    return SimpleNamespace(
                        status="succeeded",
                        errors=[],
                        legacy_payload={"ok": 0, "empty": 0, "failed": 0, "rows": 0},
                    )

                with patch.object(module, "get_settings", return_value=settings), patch.object(
                    module, "MarketDataStore",
                    side_effect=lambda base_dir: (constructed.append(base_dir) or store_token),
                ), patch.object(
                    module, "run_maintenance", side_effect=capture_maintenance
                ), patch.object(module.sys, "argv", [name]):
                    with tempfile.TemporaryDirectory() as cwd:
                        result = _call_from_directory(Path(cwd), module.main)
                self.assertEqual(result, 0)
                self.assertEqual(constructed, [configured_dir])
                self.assertEqual(requests[0][0].paths.data_dir, configured_dir)
                self.assertEqual(requests[0][1].workflow, workflow)
                self.assertIs(requests[0][2], store_token)

    def test_coverage_entrypoint_roots_configured_relative_data_path(self) -> None:
        module = _load_module(
            PROJECT_ROOT / "scripts" / "ingestion" / "build_coverage.py",
            "qbw_test_build_coverage_paths",
        )
        settings = SimpleNamespace(paths=SimpleNamespace(data_dir=Path("configured-data")))
        captured: list[Path] = []

        class FakeCoverageIndex:
            def __init__(self, data_dir: Path):
                captured.append(data_dir)
                self.cache_path = data_dir / "_coverage_index.json"

            def build(self) -> dict:
                return {}

            def summary(self, payload: dict, kind: str) -> dict:
                return {"assets": 0, "bars": 0, "bytes": 0, "start": None, "end": None}

        with patch.object(module, "get_settings", return_value=settings), patch.object(
            module, "CoverageIndex", FakeCoverageIndex
        ), patch.object(module.sys, "argv", ["build_coverage.py"]):
            with tempfile.TemporaryDirectory() as cwd:
                _call_from_directory(Path(cwd), module.main)
        self.assertEqual(captured, [PROJECT_ROOT / "configured-data"])

    def test_b1_panel_uses_root_default_but_preserves_cli_relative_path(self) -> None:
        module = _load_module(
            PROJECT_ROOT / "scripts" / "ingestion" / "build_b1_panel.py",
            "qbw_test_build_b1_panel_paths",
        )
        panel = pd.DataFrame(
            {"trade_date": ["2026-12-01"], "code": ["000001.SZ"]}
        )
        captured: list[Path] = []
        settings = SimpleNamespace(paths=SimpleNamespace(data_dir="data"))
        with tempfile.TemporaryDirectory() as temp_dir:
            sidecar = Path(temp_dir) / "b1_daily.json"
            sidecar.write_text(json.dumps({"coverage_start": "20260101", "coverage_end": "20261201"}))
            with patch.object(module, "meta_path", return_value=sidecar), patch.object(
                module, "get_settings", return_value=settings
            ), patch.object(
                module,
                "build_b1_panel",
                side_effect=lambda data_dir, **kwargs: captured.append(data_dir) or panel,
            ):
                module.main([])
                module.main(["--data-dir", "cli-relative"])
        self.assertEqual(captured, [str(PROJECT_ROOT / "data"), "cli-relative"])

    def test_serve_changes_to_project_root_before_starting_uvicorn(self) -> None:
        module = _load_module(
            PROJECT_ROOT / "scripts" / "operations" / "serve.py",
            "qbw_test_serve_working_directory",
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            project_root = temp_root / "project"
            launch_dir = temp_root / "launch"
            project_root.mkdir()
            launch_dir.mkdir()
            module.ROOT = project_root
            fake_uvicorn = ModuleType("uvicorn")
            observed_cwd: list[Path] = []
            fake_uvicorn.run = lambda *args, **kwargs: observed_cwd.append(Path.cwd())
            old_sys_path = list(sys.path)
            try:
                with patch.dict(sys.modules, {"uvicorn": fake_uvicorn}), patch.object(
                    sys, "argv", ["serve.py"]
                ), patch.dict(os.environ, {"TMP": "test-tmp", "TEMP": "test-temp"}):
                    _call_from_directory(launch_dir, module.main)
            finally:
                sys.path[:] = old_sys_path
            self.assertEqual(observed_cwd, [project_root])

    def test_legacy_wrappers_execute_the_new_entrypoint_and_forward_arguments(self) -> None:
        interpreter = sys.executable
        for wrapper_name, category in (("serve.py", "operations"), ("daily_update.py", "ingestion")):
            with self.subTest(wrapper=wrapper_name):
                with tempfile.TemporaryDirectory() as temp_dir:
                    fake_root = Path(temp_dir)
                    wrapper = fake_root / "scripts" / wrapper_name
                    target = fake_root / "scripts" / category / wrapper_name
                    run_from = fake_root / "other-working-directory"
                    target.parent.mkdir(parents=True)
                    wrapper.parent.mkdir(parents=True, exist_ok=True)
                    run_from.mkdir()
                    shutil.copy2(PROJECT_ROOT / "scripts" / wrapper_name, wrapper)
                    target.write_text(
                        "import json, sys\n"
                        "from pathlib import Path\n"
                        "Path(__file__).with_name('argv.json').write_text("
                        "json.dumps(sys.argv[1:]), encoding='utf-8')\n",
                        encoding="utf-8",
                    )

                    subprocess.run(
                        [interpreter, str(wrapper), "--sample", "value"],
                        cwd=run_from,
                        check=True,
                        capture_output=True,
                        text=True,
                    )

                    self.assertEqual(
                        json.loads((target.parent / "argv.json").read_text(encoding="utf-8")),
                        ["--sample", "value"],
                    )

    def test_scheduler_passes_the_relocated_daily_update_to_subprocess(self) -> None:
        try:
            from app.signals import scheduler
        except (ImportError, ModuleNotFoundError) as exc:
            self.skipTest(f"application dependencies are unavailable: {exc}")

        completed = SimpleNamespace(returncode=0, stdout="", stderr="")
        with patch.object(scheduler.subprocess, "run", return_value=completed) as run:
            with patch.object(scheduler.logger, "info"):
                result = scheduler.run_data_update_job()

        self.assertEqual(result["status"], "ok")
        command = run.call_args.args[0]
        self.assertEqual(Path(command[1]), PROJECT_ROOT / "scripts" / "ingestion" / "daily_update.py")
        self.assertEqual(run.call_args.kwargs["cwd"], str(PROJECT_ROOT))


if __name__ == "__main__":
    unittest.main()
