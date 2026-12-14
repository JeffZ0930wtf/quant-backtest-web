"""Measure one or more isolated B1 runs without changing application behavior.

Each worker writes its normal backtest artifacts only below the requested
report's ``.work`` sidecar. The final report stores canonical input/output
hashes so reports from the frozen before and candidate trees can be compared.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import platform
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def content_digest(value: Any) -> str:
    """Return a stable SHA256 for JSON-compatible content."""
    return hashlib.sha256(_canonical_json(value)).hexdigest()


def canonical_input_identities(identities: Any) -> list[dict[str, Any]]:
    """Keep content identity while omitting storage-location metadata."""
    if not isinstance(identities, (list, tuple)):
        return []
    fields = ("source", "kind", "asset", "sha256", "rows", "columns", "file_version")
    canonical = [
        {field: item[field] for field in fields if field in item}
        for item in identities
        if isinstance(item, Mapping)
    ]
    return sorted(
        canonical,
        key=lambda item: (
            str(item.get("kind", "")),
            str(item.get("asset", "")),
            str(item.get("source", "")),
            str(item.get("sha256", "")),
        ),
    )


def canonical_result(value: Any) -> Any:
    """Drop only path and mtime fields nested under result data_provenance."""
    def clean(item: Any, in_provenance: bool = False) -> Any:
        if isinstance(item, Mapping):
            result: dict[str, Any] = {}
            for key, child in item.items():
                text_key = str(key)
                if in_provenance and text_key in {"path", "mtime_ns"}:
                    continue
                result[text_key] = clean(child, in_provenance or text_key == "data_provenance")
            return result
        if isinstance(item, (list, tuple)):
            return [clean(child, in_provenance) for child in item]
        return item

    return clean(value)


def _frame_summary(frame: Any) -> dict[str, Any]:
    import pandas as pd

    header = {
        "columns": [str(column) for column in frame.columns],
        "dtypes": [str(dtype) for dtype in frame.dtypes],
        "index": {
            "type": type(frame.index).__name__,
            "dtype": str(frame.index.dtype),
            "name": str(frame.index.name) if frame.index.name is not None else None,
        },
    }
    values = pd.util.hash_pandas_object(frame, index=True, categorize=True).to_numpy(dtype="uint64").tobytes()
    digest = hashlib.sha256(_canonical_json(header) + values).hexdigest()
    first_date = str(frame["trade_date"].iloc[0]) if "trade_date" in frame.columns and not frame.empty else None
    last_date = str(frame["trade_date"].iloc[-1]) if "trade_date" in frame.columns and not frame.empty else None
    return {
        "rows": int(len(frame)),
        **header,
        "first_trade_date": first_date,
        "last_trade_date": last_date,
        "sha256": digest,
    }


def engine_data_summary(data: Any) -> dict[str, Any]:
    """Hash prepared EngineData values and schema without retaining table copies."""
    import pandas as pd

    parts: dict[str, Any] = {}
    for name in ("bars", "features", "selections"):
        frames = getattr(data, name)
        parts[name] = {str(key): _frame_summary(frame) for key, frame in sorted(frames.items())}
    parts["series"] = {}
    for key, series in sorted(getattr(data, "series").items()):
        header = {
            "name": series.name,
            "dtype": str(series.dtype),
            "index": {
                "type": type(series.index).__name__,
                "dtype": str(series.index.dtype),
                "name": str(series.index.name) if series.index.name is not None else None,
            },
        }
        values = pd.util.hash_pandas_object(series, index=True, categorize=True).to_numpy(dtype="uint64").tobytes()
        parts["series"][str(key)] = {
            "rows": int(len(series)),
            **header,
            "sha256": hashlib.sha256(_canonical_json(header) + values).hexdigest(),
        }
    parts["sha256"] = content_digest(parts)
    return parts


def build_b1_cases(
    *,
    year: int = 2025,
    short_start: str = "20261102",
    short_end: str = "20261201",
) -> list[dict[str, Any]]:
    """Return a compact smoke case plus annual parameter/adjustment variants."""
    annual_start, annual_end = f"{year:04d}0101", f"{year:04d}1231"

    def request(start: str, end: str, *, adjust: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        selected_params = dict(params or {})
        universe = ["all:stock"]
        return {
            "strategy": {"name": "b1-gate-v5", "params": selected_params, "universe": list(universe)},
            "universe": list(universe),
            "start_date": start,
            "end_date": end,
            "adjust": adjust,
            "initial_cash": 1_000_000.0,
        }

    return [
        {"case_id": "smoke-none", "request": request(short_start, short_end, adjust="none")},
        {"case_id": "smoke-qfq", "request": request(short_start, short_end, adjust="qfq")},
        {"case_id": "year-default-none", "request": request(annual_start, annual_end, adjust="none")},
        {
            "case_id": "year-mv-min-100-none",
            "request": request(annual_start, annual_end, adjust="none", params={"mv_min": 100}),
        },
        {"case_id": "year-default-qfq", "request": request(annual_start, annual_end, adjust="qfq")},
    ]


class StageTimer:
    """Collect nested wall spans and report only non-overlapping durations."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self._stack: list[dict[str, Any]] = []

    @contextmanager
    def measure(self, label: str) -> Iterator[None]:
        event: dict[str, Any] = {
            "label": label,
            "parent": self._stack[-1] if self._stack else None,
            "start": time.perf_counter_ns(),
            "end": None,
        }
        self.events.append(event)
        self._stack.append(event)
        try:
            yield
        finally:
            event["end"] = time.perf_counter_ns()
            self._stack.pop()

    @staticmethod
    def _duration(event: dict[str, Any]) -> int:
        end = event["end"] if event["end"] is not None else time.perf_counter_ns()
        return max(0, end - event["start"])

    def inclusive_seconds(self) -> float:
        return sum(self._duration(event) for event in self.events if event["parent"] is None) / 1e9

    def phase_summary(self) -> dict[str, dict[str, int | float]]:
        by_label: dict[str, dict[str, int | float]] = {}
        children: dict[int, list[dict[str, Any]]] = {}
        for event in self.events:
            if event["parent"] is not None:
                children.setdefault(id(event["parent"]), []).append(event)
        for event in self.events:
            inclusive = self._duration(event)
            exclusive = max(0, inclusive - sum(self._duration(child) for child in children.get(id(event), [])))
            bucket = by_label.setdefault(
                event["label"], {"calls": 0, "exclusive_seconds": 0.0}
            )
            bucket["calls"] = int(bucket["calls"]) + 1
            bucket["exclusive_seconds"] = float(bucket["exclusive_seconds"]) + exclusive / 1e9
        return by_label


def _wrap(timer: StageTimer, target: Any, attribute: str, label: str | Callable[..., str]) -> None:
    original = getattr(target, attribute)
    owner = threading.get_ident()

    @wraps(original)
    def timed(*args: Any, **kwargs: Any) -> Any:
        # Parallel readers overlap. Charge their wall time once to the calling batch.
        if threading.get_ident() != owner:
            return original(*args, **kwargs)
        active_label = label(*args, **kwargs) if callable(label) else label
        with timer.measure(active_label):
            return original(*args, **kwargs)

    setattr(target, attribute, timed)


def install_profile_wrappers(timer: StageTimer) -> None:
    """Wrap runtime boundaries for one diagnostic run; no public app API changes."""
    from app.backtest import adapters
    from app.backtest.engine import BacktestEngine
    from app.backtest.execution import BacktestExecutionService
    from app.backtest.results_models import StrategyResult
    from app.backtest.runs import BacktestRunStore
    from app.data.storage.duckdb_market_data import DuckDBMarketData
    from app.market import strategy_inputs
    from app.market.input_providers import registry as provider_registry

    _wrap(timer, BacktestExecutionService, "run", "execution_lifecycle")
    _wrap(timer, BacktestExecutionService, "_resolve_command", "request_resolution")
    _wrap(timer, adapters, "prepare_engine_data", "adapter_input_dispatch")
    _wrap(timer, BacktestRunStore, "create", "result_record_open")
    _wrap(timer, BacktestRunStore, "update_request_snapshot", "result_snapshot_update")
    _wrap(timer, BacktestRunStore, "save_success", "result_save_finalize")
    _wrap(timer, BacktestRunStore, "_write_record", "result_record_write")
    _wrap(timer, StrategyResult, "to_dict", "result_serialize")
    _wrap(timer, BacktestEngine, "run", "engine_run_overhead")
    _wrap(timer, BacktestEngine, "_initialize", "engine_initialization")
    _wrap(timer, BacktestEngine, "_load_prices", "price_batch")
    _wrap(timer, BacktestEngine, "_run_callbacks", "engine_calculation")
    _wrap(timer, BacktestEngine, "_build_result", "result_construction")
    _wrap(timer, DuckDBMarketData, "history", "market_history_read")
    _wrap(timer, DuckDBMarketData, "daily_basic", "market_feature_read")
    _wrap(timer, DuckDBMarketData, "_select_from_parquet", "duckdb_query")
    _wrap(timer, provider_registry, "provider_context", "provider_context_copy")
    _wrap(timer, strategy_inputs, "prepare_engine_data", "input_preparation")
    _wrap(timer, strategy_inputs, "_invoke_provider", _provider_phase)
    _wrap(timer, strategy_inputs, "_prepare_warehouse_bars", "warehouse_input_prepare")
    _wrap(timer, strategy_inputs, "_prepare_daily_basic", "feature_prepare_daily_basic")
    _wrap(timer, strategy_inputs, "_prepare_st_status", "feature_prepare_st_status")
    _wrap(timer, strategy_inputs, "_prepare_circ_mv", "feature_prepare_circ_mv")
    _wrap(timer, strategy_inputs, "_prepare_b1_selection", "selection_prepare_b1")
    _wrap(timer, strategy_inputs, "_prepare_provider_bars", "bars_normalize_window")
    _wrap(timer, strategy_inputs, "_prepare_provider_series", "series_normalize_window")
    _wrap(timer, strategy_inputs, "_prepare_provider_frame", "feature_selection_normalize")
    _wrap(timer, strategy_inputs, "_normalize_bars", "bar_normalization")
    _wrap(timer, strategy_inputs, "_date_text_series", "date_normalization")
    _wrap(timer, strategy_inputs, "_window_sorted_frame", "date_window_clip")
    _wrap(timer, strategy_inputs, "_window_frame", "date_window_sort")
    _wrap(timer, strategy_inputs, "_prepare_screener", "screener_build")
    _wrap(timer, strategy_inputs, "_prepare_series", "amv_series_prepare")
    _wrap(timer, provider_registry.InputProviderRegistry, "resolve", "provider_resolve")


def _provider_phase(*args: Any, **kwargs: Any) -> str:
    if len(args) >= 3:
        kind, name = str(args[1]), str(args[2])
    else:
        kind, name = str(kwargs.get("kind", "provider")), str(kwargs.get("name", "unknown"))
    return f"provider_{kind}_{name}"


def build_settings(data_dir: str | Path, result_dir: str | Path) -> Any:
    """Build isolated settings: frozen inputs are read from data_dir, writes use result_dir."""
    from app.core.config import PathSettings, Settings

    return Settings(paths=PathSettings(data_dir=Path(data_dir), result_dir=Path(result_dir)))


def _resolve_data_dir(explicit: str | None) -> Path:
    from app.core.config import PROJECT_ROOT

    value = explicit or os.environ.get("QUANT_DATA_DIR")
    if not value:
        raise ValueError("provide --data-dir or set QUANT_DATA_DIR in the isolated runtime environment")
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    resolved = path.resolve()
    if not resolved.is_dir():
        raise FileNotFoundError(f"data directory does not exist: {resolved}")
    return resolved


def _peak_rss_mib() -> float:
    try:
        import resource
    except ImportError as exc:  # pragma: no cover - Linux staging provides resource
        raise RuntimeError("peak RSS measurement requires the resource module on this host") from exc
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # ru_maxrss is KiB on Linux and bytes on macOS.
    return float(value / (1024 if sys.platform.startswith("linux") else 1024 * 1024))


def _record_summary(
    snapshot: Mapping[str, Any],
    result: Mapping[str, Any],
    elapsed: float,
    peak_rss_mib: float,
    timer: StageTimer | None,
    *,
    engine_data: dict[str, Any] | None = None,
    diagnostic_seconds: float | None = None,
) -> dict[str, Any]:
    inputs = snapshot.get("inputs", {}) if isinstance(snapshot, dict) else {}
    identities = canonical_input_identities(inputs.get("identities", []))
    scope = snapshot.get("scope", {}) if isinstance(snapshot, dict) else {}
    assets = scope.get("assets", []) if isinstance(scope, dict) else []
    assets = sorted(
        (
            f"{item.get('asset_type')}:{item.get('code')}"
            if isinstance(item, Mapping)
            else str(item)
        )
        for item in assets
    )
    strategy = snapshot.get("strategy", {}) if isinstance(snapshot, dict) else {}
    policy = snapshot.get("policy", {}) if isinstance(snapshot, dict) else {}
    requirements = inputs.get("requirements", {}) if isinstance(inputs, dict) else {}
    facets = {
        "strategy_key": strategy.get("key"),
        "strategy_source_sha256": strategy.get("source_hash"),
        "params": strategy.get("params", {}),
        "start_date": scope.get("start_date"),
        "end_date": scope.get("end_date"),
        "frequency": scope.get("frequency"),
        "adjust": scope.get("adjust"),
        "universe_count": len(assets),
        "universe_sha256": content_digest(assets),
        "requirements": requirements,
        "policy_sha256": policy.get("hash"),
    }
    phases = timer.phase_summary() if timer is not None else None
    data_provenance = inputs.get("provenance", {}) if isinstance(inputs, dict) else {}
    return {
        "wall_seconds": elapsed,
        "peak_rss_mib": peak_rss_mib,
        "facets": facets,
        "facets_sha256": content_digest(facets),
        "input_identities": identities,
        "input_count": len(identities),
        "input_sha256": content_digest(identities),
        "result_sha256": content_digest(canonical_result(result)),
        "raw_result_sha256": content_digest(result),
        "data_provenance": data_provenance,
        "result_summary": {
            "strategy_name": result.get("strategy_name"),
            "trade_count": len(result.get("trades", [])),
            "equity_points": len(result.get("equity_curve", [])),
            "metrics": result.get("metrics", {}),
        },
        "stages_exclusive": phases,
        "profiled_stage_wall_seconds": timer.inclusive_seconds() if timer is not None else None,
        "engine_data": engine_data,
        "diagnostic_seconds": diagnostic_seconds,
    }


def _run_once(
    request_path: Path,
    case_output: Path,
    *,
    data_dir: Path,
    profile: bool,
) -> dict[str, Any]:
    from app.backtest.commands import RunCommand
    from app.backtest import adapters
    from app.backtest.execution import BacktestExecutionService
    from app.backtest.runs import BacktestRunStore
    from app.core.config import PROJECT_ROOT
    from app.tasks.service import TaskService

    request = json.loads(request_path.read_text(encoding="utf-8"))
    if not isinstance(request, dict):
        raise ValueError("request must be a JSON object")
    work_dir = case_output.resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    result_dir = work_dir / "results"
    settings = build_settings(data_dir, result_dir)
    tasks = TaskService(result_dir)
    captured_snapshot: dict[str, Any] = {}
    captured_data: dict[str, Any] = {}
    original_update_snapshot = BacktestRunStore.update_request_snapshot

    @wraps(original_update_snapshot)
    def capture_snapshot(store: Any, record: Any, snapshot: dict[str, Any]) -> Any:
        captured_snapshot["value"] = snapshot
        return original_update_snapshot(store, record, snapshot)

    BacktestRunStore.update_request_snapshot = capture_snapshot
    timer = StageTimer() if profile else None
    if timer is not None:
        original_prepare = adapters.prepare_engine_data

        @wraps(original_prepare)
        def capture_engine_data(*args: Any, **kwargs: Any) -> Any:
            data = original_prepare(*args, **kwargs)
            captured_data["value"] = data
            return data

        adapters.prepare_engine_data = capture_engine_data
        install_profile_wrappers(timer)
    service = BacktestExecutionService(settings, tasks)
    command = RunCommand(entry="unified", payload=copy.deepcopy(request), persist=True)
    started = time.perf_counter()
    try:
        outcome = service.run(command)
        elapsed = time.perf_counter() - started
        peak_rss = _peak_rss_mib()
    finally:
        service.shutdown(wait=True)
    if outcome.backtest_id is None:
        raise RuntimeError("persisted profiling run did not create a backtest result")
    snapshot = captured_snapshot.get("value")
    if not isinstance(snapshot, Mapping):
        raise RuntimeError("run did not expose its frozen input snapshot")
    diagnostic_started = time.perf_counter()
    engine_data = captured_data.get("value")
    data_summary = engine_data_summary(engine_data) if engine_data is not None else None
    diagnostic_seconds = time.perf_counter() - diagnostic_started if timer is not None else None
    return _record_summary(
        snapshot,
        outcome.payload,
        elapsed,
        peak_rss,
        timer,
        engine_data=data_summary,
        diagnostic_seconds=diagnostic_seconds,
    )


def _worker_main(args: argparse.Namespace) -> int:
    data_dir = _resolve_data_dir(args.data_dir)
    summary = _run_once(
        Path(args._worker_request),
        Path(args._worker_output),
        data_dir=data_dir,
        profile=args._worker_profile,
    )
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True, allow_nan=False))
    return 0


def _run_worker(
    request_path: Path,
    output_dir: Path,
    *,
    data_dir: Path | None,
    profiled: bool,
) -> dict[str, Any]:
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--_worker-request",
        str(request_path.resolve()),
        "--_worker-output",
        str(output_dir.resolve()),
    ]
    if data_dir is not None:
        command.extend(("--data-dir", str(data_dir.resolve())))
    if profiled:
        command.append("--_worker-profile")
    completed = subprocess.run(command, cwd=ROOT, text=True, capture_output=True, check=False)
    if completed.returncode != 0:
        detail = completed.stderr.strip() or completed.stdout.strip() or f"exit code {completed.returncode}"
        raise RuntimeError(f"{output_dir.name} worker failed: {detail}")
    try:
        summary = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{output_dir.name} worker did not return JSON: {completed.stdout[-1000:]}") from exc
    if not isinstance(summary, dict):
        raise RuntimeError(f"{output_dir.name} worker returned an invalid summary")
    return summary


def _case_report(
    case_id: str,
    request: Mapping[str, Any],
    output_dir: Path,
    *,
    repeats: int,
    data_dir: Path | None,
    run_unprofiled: bool,
    run_profiled: bool,
) -> dict[str, Any]:
    if run_unprofiled and repeats <= 0:
        raise ValueError("repeats must be positive")
    if not run_unprofiled and not run_profiled:
        raise ValueError("at least one timing mode must be enabled")
    case_dir = output_dir / ".work" / case_id
    case_dir.mkdir(parents=True, exist_ok=True)
    request_path = case_dir / "request.json"
    request_path.write_text(json.dumps(request, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    measurements: list[dict[str, Any]] = []
    if run_unprofiled:
        for repeat in range(1, repeats + 1):
            measurements.append(
                {
                    "repeat": repeat,
                    "timing_mode": "unprofiled",
                    **_run_worker(
                        request_path,
                        case_dir / f"repeat-{repeat}" / "unprofiled",
                        data_dir=data_dir,
                        profiled=False,
                    ),
                }
            )
    if run_profiled:
        measurements.append(
            {
                "repeat": 1,
                "timing_mode": "profiled",
                **_run_worker(
                    request_path,
                    case_dir / "profiled",
                    data_dir=data_dir,
                    profiled=True,
                ),
            }
        )
    hashes = {(item["input_sha256"], item["result_sha256"], item["facets_sha256"]) for item in measurements}
    if len(hashes) != 1:
        raise RuntimeError(f"{case_id} produced different inputs, facets, or results across timing modes")
    return {
        "case_id": case_id,
        "request_sha256": content_digest(request),
        "measurements": measurements,
        "input_sha256": measurements[0]["input_sha256"],
        "result_sha256": measurements[0]["result_sha256"],
        "facets_sha256": measurements[0]["facets_sha256"],
    }


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", type=Path, help="one unified backtest request JSON")
    parser.add_argument("--output", type=Path, help="report JSON destination")
    parser.add_argument("--data-dir", help="frozen data root; defaults to isolated QUANT_DATA_DIR")
    parser.add_argument("--suite", choices=("b1-smoke", "b1-full"), default="b1-smoke")
    parser.add_argument("--case", action="append", help="case id filter for the selected suite; can repeat")
    parser.add_argument("--year", type=int, default=2025)
    parser.add_argument("--short-start", default="20261102")
    parser.add_argument("--short-end", default="20261201")
    parser.add_argument("--repeats", type=int, default=1, help="unprofiled runs per case; profiling runs once")
    parser.add_argument("--no-profile", action="store_true", help="skip the diagnostic profiled run")
    parser.add_argument("--profile-only", action="store_true", help="run only the diagnostic profile, with no timing-only run")
    parser.add_argument("--_worker-request", help=argparse.SUPPRESS)
    parser.add_argument("--_worker-output", help=argparse.SUPPRESS)
    parser.add_argument("--_worker-profile", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if bool(args._worker_request) != bool(args._worker_output):
        parser.error("worker request and output must be provided together")
    if args._worker_request:
        return args
    if args.no_profile and args.profile_only:
        parser.error("--no-profile cannot be combined with --profile-only")
    if args.request is not None and args.output is None:
        parser.error("--output is required with --request")
    if args.request is None and args.output is None:
        parser.error("--output is required")
    if args.request is not None and (args.case or args.suite != "b1-smoke"):
        parser.error("--request cannot be combined with --case or a non-default --suite")
    return args


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args._worker_request:
        return _worker_main(args)

    output = args.output.expanduser().resolve()
    data_dir = _resolve_data_dir(args.data_dir) if args.data_dir else None
    if args.request is not None:
        request = json.loads(args.request.read_text(encoding="utf-8"))
        if not isinstance(request, dict):
            raise ValueError("request must be a JSON object")
        cases = [{"case_id": args.request.stem, "request": request}]
    else:
        cases = build_b1_cases(year=args.year, short_start=args.short_start, short_end=args.short_end)
        if args.suite == "b1-smoke":
            cases = cases[:2]
        if args.case:
            selected = set(args.case)
            cases = [case for case in cases if case["case_id"] in selected]
            missing = selected - {case["case_id"] for case in cases}
            if missing:
                raise ValueError(f"unknown B1 case ids: {', '.join(sorted(missing))}")
    report = {
        "schema_version": 1,
        "tool": "profile_backtest",
        "created_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "host": platform.node(),
        "python": platform.python_version(),
        "data_root": str(data_dir) if data_dir else os.environ.get("QUANT_DATA_DIR"),
        "repeats": args.repeats,
        "unprofiled_runs_per_case": 0 if args.profile_only else args.repeats,
        "profile_runs_per_case": 0 if args.no_profile else 1,
        "cases": [
            _case_report(
                case["case_id"],
                case["request"],
                output.parent,
                repeats=args.repeats,
                data_dir=data_dir,
                run_unprofiled=not args.profile_only,
                run_profiled=not args.no_profile,
            )
            for case in cases
        ],
    }
    _write_json(output, report)
    print(json.dumps({"output": str(output), "cases": len(report["cases"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
