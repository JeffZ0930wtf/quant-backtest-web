from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

import pandas as pd


_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "operations" / "profile_backtest.py"
profile_backtest = None
if _SCRIPT.is_file():
    _SPEC = importlib.util.spec_from_file_location("profile_backtest_harness", _SCRIPT)
    assert _SPEC is not None and _SPEC.loader is not None
    profile_backtest = importlib.util.module_from_spec(_SPEC)
    sys.modules[_SPEC.name] = profile_backtest
    _SPEC.loader.exec_module(profile_backtest)


def _harness():
    assert profile_backtest is not None, "profiling harness is not implemented"
    return profile_backtest


def test_b1_suite_covers_short_and_representative_parameter_facets() -> None:
    cases = _harness().build_b1_cases(year=2025, short_start="20261102", short_end="20261201")

    assert [case["case_id"] for case in cases] == [
        "smoke-none",
        "smoke-qfq",
        "year-default-none",
        "year-mv-min-100-none",
        "year-default-qfq",
    ]
    requests = {case["case_id"]: case["request"] for case in cases}
    assert requests["smoke-none"]["start_date"] == "20261102"
    assert requests["smoke-none"]["end_date"] == "20261201"
    assert requests["smoke-none"]["adjust"] == "none"
    assert requests["smoke-qfq"]["adjust"] == "qfq"
    assert requests["year-default-none"]["start_date"] == "20250101"
    assert requests["year-default-none"]["end_date"] == "20251231"
    assert requests["year-default-none"]["strategy"]["params"] == {}
    assert requests["year-mv-min-100-none"]["strategy"]["params"] == {"mv_min": 100}
    assert requests["year-default-qfq"]["adjust"] == "qfq"


def test_input_fingerprint_ignores_staging_paths_but_keeps_content_hashes() -> None:
    before = [
        {
            "source": "warehouse",
            "kind": "daily",
            "asset": "stock:600000.SH",
            "path": "/staging/before/data.parquet",
            "size": 123,
            "mtime_ns": 111,
            "sha256": "a" * 64,
            "rows": 20,
            "columns": ["trade_date", "close"],
        }
    ]
    candidate = [{**before[0], "path": "/staging/candidate/data.parquet", "size": 456, "mtime_ns": 999}]

    harness = _harness()
    canonical_before = harness.canonical_input_identities(before)
    canonical_candidate = harness.canonical_input_identities(candidate)

    assert canonical_before == canonical_candidate
    assert harness.content_digest(canonical_before) == harness.content_digest(canonical_candidate)
    changed_content = [{**candidate[0], "sha256": "b" * 64}]
    assert harness.content_digest(canonical_before) != harness.content_digest(
        harness.canonical_input_identities(changed_content)
    )


def test_result_fingerprint_ignores_only_provenance_location_metadata() -> None:
    harness = _harness()
    before = {
        "metrics": {"total_return": 0.25},
        "warnings": ["kept"],
        "payload": {
            "data_provenance": {
                "inputs": [{"kind": "daily", "path": "/before/file.parquet", "mtime_ns": 1, "sha256": "a" * 64}]
            }
        },
    }
    candidate = {
        **before,
        "payload": {
            "data_provenance": {
                "inputs": [{"kind": "daily", "path": "/candidate/file.parquet", "mtime_ns": 2, "sha256": "a" * 64}]
            }
        },
    }

    assert harness.content_digest(harness.canonical_result(before)) == harness.content_digest(
        harness.canonical_result(candidate)
    )
    changed_warning = {**candidate, "warnings": ["changed"]}
    assert harness.content_digest(harness.canonical_result(before)) != harness.content_digest(
        harness.canonical_result(changed_warning)
    )
    changed_data = {
        **candidate,
        "payload": {
            "data_provenance": {
                "inputs": [{"kind": "daily", "path": "/candidate/file.parquet", "mtime_ns": 2, "sha256": "b" * 64}]
            }
        },
    }
    assert harness.content_digest(harness.canonical_result(before)) != harness.content_digest(
        harness.canonical_result(changed_data)
    )


def test_engine_data_summary_keeps_frame_values_dtypes_columns_and_indexes() -> None:
    harness = _harness()
    data = type("Data", (), {})()
    data.bars = {"stock:600000.SH": pd.DataFrame({"trade_date": ["20250102"], "close": [10.0]})}
    data.series = {"amv": pd.Series([1.0], index=pd.to_datetime(["2025-01-02"]), name="amv")}
    data.features = {"st_status": pd.DataFrame({"trade_date": ["20250102"], "is_st": [False]})}
    data.selections = {"b1": pd.DataFrame({"trade_date": ["20250102"], "code": ["600000.SH"], "score": [1.5]})}

    summary = harness.engine_data_summary(data)

    bar = summary["bars"]["stock:600000.SH"]
    assert bar["columns"] == ["trade_date", "close"]
    assert bar["dtypes"] == ["object", "float64"]
    assert bar["rows"] == 1
    assert len(bar["sha256"]) == 64
    assert summary["series"]["amv"]["index"]["dtype"] == "datetime64[ns]"
    changed = type("Data", (), {})()
    changed.bars = {"stock:600000.SH": data.bars["stock:600000.SH"].assign(close=[11.0])}
    changed.series, changed.features, changed.selections = data.series, data.features, data.selections
    assert harness.engine_data_summary(changed)["bars"]["stock:600000.SH"]["sha256"] != bar["sha256"]


def test_nested_profile_phases_are_reported_as_disjoint_durations(monkeypatch) -> None:
    harness = _harness()
    ticks = iter((100, 110, 130, 150))

    class FixedClock:
        @staticmethod
        def perf_counter_ns() -> int:
            return next(ticks)

    monkeypatch.setattr(harness, "time", FixedClock())
    timer = harness.StageTimer()
    with timer.measure("input_prepare"):
        with timer.measure("market_read"):
            pass

    phases = timer.phase_summary()

    assert set(phases) == {"input_prepare", "market_read"}
    assert all(item["calls"] == 1 and item["exclusive_seconds"] >= 0 for item in phases.values())
    exclusive_nanoseconds = {
        name: round(item["exclusive_seconds"] * 1_000_000_000)
        for name, item in phases.items()
    }
    assert exclusive_nanoseconds == {"input_prepare": 30, "market_read": 20}
    assert round(timer.inclusive_seconds() * 1_000_000_000) == 50
    assert sum(exclusive_nanoseconds.values()) == 50


def test_cli_can_run_low_overhead_repeats_without_an_extra_profile() -> None:
    args = _harness()._parse_args(
        ["--request", "request.json", "--output", "report.json", "--repeats", "2", "--no-profile"]
    )

    assert args.no_profile is True


def test_cli_supports_a_single_profile_only_for_long_cases() -> None:
    args = _harness()._parse_args(
        [
            "--output",
            "report.json",
            "--suite",
            "b1-full",
            "--case",
            "year-default-qfq",
            "--profile-only",
        ]
    )

    assert args.profile_only is True

