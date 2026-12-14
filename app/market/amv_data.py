"""Portable readers for the local 0AMV reference data used by charts and inputs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.backtest.provenance import stable_file_evidence
from app.core.config import get_settings
from app.core.paths import (
    amv_reference_data_dir,
    amv_series_dir,
    configured_data_dir,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"
AMV_DATA_DIR = amv_reference_data_dir(DEFAULT_DATA_DIR)
DEFAULT_AMV_PATH = amv_series_dir(DEFAULT_DATA_DIR) / "amv_partial.npy"
DEFAULT_CALENDAR_PATH = amv_series_dir(DEFAULT_DATA_DIR) / "calendar.json"
DEFAULT_PRICE_CODE = "etf512100_qfq"


def _data_root(data_dir: str | Path | None = None) -> Path:
    if data_dir is not None:
        path = Path(data_dir).expanduser()
        return path if path.is_absolute() else PROJECT_ROOT / path
    return configured_data_dir(get_settings())


def resolve_amv_path(
    amv_path: str | Path | None = None, *, data_dir: str | Path | None = None
) -> Path:
    path = (
        Path(amv_path)
        if amv_path is not None
        else amv_series_dir(_data_root(data_dir)) / "amv_partial.npy"
    )
    if amv_path is not None and not path.is_absolute():
        path = PROJECT_ROOT / path
    if not path.exists():
        raise FileNotFoundError(f"0AMV 序列文件不存在：{path}")
    return path


def resolve_calendar_path(
    calendar_path: str | Path | None = None, *, data_dir: str | Path | None = None
) -> Path:
    path = (
        Path(calendar_path)
        if calendar_path is not None
        else amv_series_dir(_data_root(data_dir)) / "calendar.json"
    )
    if calendar_path is not None and not path.is_absolute():
        path = PROJECT_ROOT / path
    if not path.exists():
        raise FileNotFoundError(f"0AMV 交易日历文件不存在：{path}")
    return path


def resolve_price_path(price_code: str = DEFAULT_PRICE_CODE, data_dir: str | Path | None = None) -> Path:
    """Locate a portable reference OHLC CSV under the configured data root."""
    base = amv_reference_data_dir(_data_root(data_dir))
    code = (price_code or DEFAULT_PRICE_CODE).strip()
    candidates = [base / f"{code}.csv"]
    digits = code.split(".")[0]
    if digits and digits != code:
        candidates.append(base / f"etf{digits}_qfq.csv")
    if digits.isdigit():
        candidates.append(base / f"etf{digits}_qfq.csv")
    for candidate in candidates:
        if candidate.exists():
            return candidate
    raise FileNotFoundError(f"价格文件不存在：{candidates[0]}")


def _file_evidence(path: Path, role: str) -> dict[str, Any]:
    try:
        return stable_file_evidence(path, role=role)
    except Exception:
        return {"path": str(path), "role": role, "sha256": None, "size": None, "mtime_ns": None, "stable": False}


def _stable_read(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    stable = all(before.get(key) == after.get(key) for key in ("sha256", "size", "mtime_ns"))
    return {**before, "stable": bool(stable), "sha256": before.get("sha256") if stable else None}


def load_amv_series(
    amv_path: str | Path | None = None,
    calendar_path: str | Path | None = None,
    *,
    data_dir: str | Path | None = None,
) -> pd.Series:
    values_path = resolve_amv_path(amv_path, data_dir=data_dir)
    calendar_file = resolve_calendar_path(calendar_path, data_dir=data_dir)
    values_before = _file_evidence(values_path, "amv_values")
    values = np.asarray(np.load(values_path), dtype=float)
    values_after = _file_evidence(values_path, "amv_values")
    calendar_before = _file_evidence(calendar_file, "amv_calendar")
    calendar_text = calendar_file.read_text(encoding="utf-8")
    calendar_after = _file_evidence(calendar_file, "amv_calendar")
    dates = json.loads(calendar_text)
    if len(values) != len(dates):
        raise ValueError(f"0AMV 数值 {len(values)} 个，但日历 {len(dates)} 个，长度不一致。")
    series = pd.Series(values, index=pd.to_datetime(dates), dtype=float).sort_index()
    series = series[series > 0]
    series.attrs["_qbw_input_evidence"] = [
        _stable_read(values_before, values_after),
        _stable_read(calendar_before, calendar_after),
    ]
    return series


def load_price_frame(
    price_code: str = DEFAULT_PRICE_CODE, data_dir: str | Path | None = None
) -> pd.DataFrame:
    path = resolve_price_path(price_code, data_dir=data_dir)
    before = _file_evidence(path, "reference_price")
    frame = pd.read_csv(path, parse_dates=["date"])
    after = _file_evidence(path, "reference_price")
    for column in ("open", "high", "low", "close", "volume", "amount", "pct"):
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    result = frame.set_index("date").sort_index()
    result.attrs["_qbw_input_evidence"] = [_stable_read(before, after)]
    return result
