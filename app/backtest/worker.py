"""One bounded Linux process per whole-market run. The parent alone owns task/history writes."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from typing import TYPE_CHECKING

from app.backtest.memory import available_bytes, worker_budget

if TYPE_CHECKING:
    from app.backtest.adapters import AdapterContext
    from app.backtest.data import DataRequirements
    from app.backtest.run_settings import ResolvedRunSettings


def needs_worker(requirements: DataRequirements) -> bool:
    return sys.platform == "linux" and requirements.universe == "all_a"


def _publish(path: Path, obj: object) -> None:
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as stream:
        json.dump(obj, stream, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    os.replace(tmp, path)


def _read(path: Path):
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def run_worker(context: AdapterContext, prepared: ResolvedRunSettings) -> dict:
    with TemporaryDirectory(prefix="qbw-run-") as tmp:
        folder = Path(tmp)
        _publish(folder / "job.json", {
            "payload": prepared.frozen_payload({}),
            "lineage": context.request_snapshot.get("lineage"),
            "paths": {**context.settings.paths.model_dump(mode="json"),
                      "result_dir": str(context.settings.paths.result_dir.resolve())},
        })
        available = available_bytes()
        limit = worker_budget(available)
        # Apply the address-space ceiling before Python or numerical libraries load.
        # The child inherits no service-wide resource changes, even with concurrent runs.
        command = [
            "prlimit", f"--as={limit}:{limit}", "--stack=2097152:",
            sys.executable, "-B", "-m", "app.backtest.worker", tmp,
        ]
        env = {**os.environ, "MALLOC_ARENA_MAX": "2", "OPENBLAS_NUM_THREADS": "1",
               "OMP_NUM_THREADS": "1", "ARROW_DEFAULT_MEMORY_POOL": "system"}
        with subprocess.Popen(command, cwd=context.settings.project_root, env=env) as child:
            try:
                _follow(child, folder, context)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
        if child.returncode:
            if (folder / "error.json").exists():
                raise ValueError(_read(folder / "error.json"))
            raise RuntimeError(f"回测进程异常退出，内存上限 {limit // 2**20} MiB，退出码 {child.returncode}")
        result = _read(folder / "result.json")
        stats = _read(folder / "stats.json")
        if stats["limit_bytes"] != limit or stats["peak_rss_bytes"] > limit:
            raise RuntimeError("回测进程的内存上限校验未通过")
        stats["available_bytes"] = available
        result["payload"]["runtime"] = stats
        return result


def _follow(child: subprocess.Popen, folder: Path, context: AdapterContext) -> None:
    progress = folder / "progress.json"
    snapshot = folder / "snapshot.json"
    published = False
    while True:
        finished = child.poll() is not None
        if progress.exists():
            context.report_progress(*_read(progress))
        else:
            context.report_progress(0, None, "准备：正在启动独立回测进程")
        if not published and snapshot.exists():
            context.update_request_snapshot(_read(snapshot))
            published = True
        if finished:
            return
        time.sleep(0.1)


def _main(folder: Path) -> None:
    import resource
    from app.backtest.adapters import AdapterContext, execute_prepared
    from app.backtest.run_settings import prepare_run_settings
    from app.core.config import Settings

    job = _read(folder / "job.json")
    settings = Settings(paths=job["paths"])
    prepared = prepare_run_settings(job["payload"], settings)
    last_at = 0.0

    def progress(done: int, total: int | None, message: str) -> None:
        nonlocal last_at
        now = time.monotonic()
        if now - last_at >= 0.1 or done == total:
            _publish(folder / "progress.json", [done, total, message])
            last_at = now

    stats = {"limit_bytes": resource.getrlimit(resource.RLIMIT_AS)[1]}
    context = AdapterContext(
        settings=settings, persist=False, command_entry="unified", effective_entry="unified",
        request_snapshot={"lineage": job["lineage"]}, _open_backtest=lambda *_: None,
        _progress=progress, _update_request_snapshot=lambda snapshot: _publish(folder / "snapshot.json", snapshot),
        runtime_stats=stats,
    )
    result = execute_prepared(context, prepared)
    _publish(folder / "result.json", result)
    status = Path("/proc/self/status").read_text().splitlines()
    stats["peak_rss_bytes"] = next(int(line.split()[1]) * 1024 for line in status if line.startswith("VmHWM:"))
    stats["peak_virtual_bytes"] = next(int(line.split()[1]) * 1024 for line in status if line.startswith("VmPeak:"))
    _publish(folder / "stats.json", stats)


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    try:
        _main(folder)
    except (ValueError, FileNotFoundError) as error:
        _publish(folder / "error.json", str(error))
        sys.exit(1)
    except MemoryError:
        _publish(folder / "error.json", "本次回测超出可用内存的 1/20，请缩小范围或稍后重试")
        sys.exit(1)
