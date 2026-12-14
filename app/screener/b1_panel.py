"""Build and validate the versioned, per-day B1 candidate panel.

The panel is a read-optimized cache for the shared pure rules in
``app.screener.b1_rules``. Its sidecar records price-data coverage separately
from signal dates so an empty latest day remains a covered day.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

import duckdb
import numpy as np
import pandas as pd

from app.backtest.data import normalize_daily_date
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.market.scope import AdjustMode, AssetType
from app.screener.b1_rules import B1_DEFAULTS, compute_b1_rows


PANEL_VERSION = 4
B1_RULES_VERSION = 1
_B1_READ_FIELDS = [
    "trade_date", "open", "high", "low", "close", "volume", "vol", "adj_factor",
]
_PANEL_COLUMNS = ["trade_date", "code", "score"]
_PANEL_FRAME_CACHE: dict[tuple[Any, ...], tuple[pd.DataFrame, dict[str, Any]]] = {}
_PANEL_MAPPING_CACHE: dict[tuple[Any, ...], dict[str, list[tuple[str, float]]]] = {}


def panel_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / "screen" / "b1_daily.parquet"


def meta_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / "screen" / "b1_daily.json"


def to_qfq(frame: pd.DataFrame) -> pd.DataFrame:
    """Compatibility helper for the former standalone qfq implementation."""
    if frame is None or "adj_factor" not in frame.columns:
        return frame
    adj = pd.to_numeric(frame["adj_factor"], errors="coerce")
    if adj.isna().all():
        return frame
    adj = adj.ffill().bfill()
    last = float(adj.iloc[-1])
    if not np.isfinite(last) or last <= 0:
        return frame
    factor = (adj / last).to_numpy(dtype=float)
    out = frame.copy()
    for col in ("open", "high", "low", "close"):
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").to_numpy(dtype=float) * factor
    return out


def _source_paths(data_dir: Path) -> list[tuple[str, Path]]:
    root = data_dir / "stock" / "daily"
    if not root.exists():
        raise FileNotFoundError(f"本地没有股票日线目录：{root}")
    return [
        (child.name[len("code=") :], child / "data.parquet")
        for child in sorted(root.iterdir())
        if child.is_dir()
        and child.name.startswith("code=")
        and (child / "data.parquet").is_file()
    ]


def _relative_source_path(data_dir: Path, path: Path) -> str:
    return path.relative_to(data_dir).as_posix()


def _source_stat(data_dir: Path, code: str, path: Path) -> dict[str, Any]:
    stat = path.stat()
    return {
        "path": _relative_source_path(data_dir, path),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }


def _normalized_bars(frame: pd.DataFrame, code: str) -> pd.DataFrame:
    if frame.empty:
        raise ValueError(f"B1行情数据为空：{code}")
    if "trade_date" not in frame.columns or "close" not in frame.columns:
        raise ValueError(f"B1行情缺少 trade_date / close：{code}")
    if "volume" not in frame.columns and "vol" not in frame.columns:
        raise ValueError(f"B1行情缺少 volume / vol：{code}")
    if "low" not in frame.columns or "high" not in frame.columns:
        raise ValueError(f"B1行情缺少 low / high：{code}")
    data = frame.copy()
    try:
        data["trade_date"] = data["trade_date"].map(normalize_daily_date)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"B1行情日期无效：{code}") from exc
    if data["trade_date"].duplicated().any():
        raise ValueError(f"B1行情日期重复：{code}")
    return data.sort_values("trade_date").reset_index(drop=True)


def _coverage(
    dates: pd.Series,
    *,
    start: str | None,
    end: str | None,
) -> tuple[str, str]:
    values = dates.astype(str)
    if start:
        values = values.loc[values >= str(start)]
    if end:
        values = values.loc[values <= str(end)]
    if values.empty:
        return "", ""
    return str(values.min()), str(values.max())


def _params(
    *,
    window: int,
    ratio: float,
    min_days: int,
    j_max: float,
    pct_min: float,
    pct_max: float,
) -> dict[str, Any]:
    return {
        "window": int(window),
        "ratio": float(ratio),
        "min_days": int(min_days),
        "j_max": float(j_max),
        "pct_min": float(pct_min),
        "pct_max": float(pct_max),
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _panel_cache_key(path: Path, sidecar: Path, adjust: str, params: dict[str, Any]) -> tuple[Any, ...]:
    panel_stat = path.stat()
    meta_stat = sidecar.stat()
    encoded_params = json.dumps(params, sort_keys=True, separators=(",", ":"))
    return (
        str(path.resolve()),
        panel_stat.st_size,
        panel_stat.st_mtime_ns,
        meta_stat.st_size,
        meta_stat.st_mtime_ns,
        adjust,
        encoded_params,
    )


def read_b1_panel_cache(
    data_dir: str | Path,
    *,
    adjust: str = "qfq",
    params: dict[str, Any] | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]] | None:
    """Read a fully bound cache or return ``None`` when it must be recomputed."""
    target = panel_path(data_dir)
    sidecar = meta_path(data_dir)
    expected_adjust = AdjustMode(adjust).value
    expected_params = dict(B1_DEFAULTS if params is None else params)
    expected_params.pop("adjust", None)
    try:
        if not target.is_file() or not sidecar.is_file():
            return None
        key = _panel_cache_key(target, sidecar, expected_adjust, expected_params)
        cached = _PANEL_FRAME_CACHE.get(key)
        if cached is not None:
            return cached
        metadata = json.loads(sidecar.read_text(encoding="utf-8"))
        if not isinstance(metadata, dict):
            return None
        identity = metadata.get("panel_identity", {})
        code_inputs = metadata.get("code_inputs")
        if (
            metadata.get("version") != PANEL_VERSION
            or metadata.get("rules_version") != B1_RULES_VERSION
            or metadata.get("adjust") != expected_adjust
            or metadata.get("params") != expected_params
            or not isinstance(identity, dict)
            or not isinstance(code_inputs, dict)
            or any(not isinstance(record, dict) for record in code_inputs.values())
        ):
            return None
        if any(
            not isinstance(record.get("path"), str)
            or not isinstance(record.get("size"), int)
            or not isinstance(record.get("mtime_ns"), int)
            or not isinstance(record.get("coverage_start"), str)
            or not isinstance(record.get("coverage_end"), str)
            for record in code_inputs.values()
        ):
            return None
        stat = target.stat()
        if identity.get("size") != stat.st_size or identity.get("mtime_ns") != stat.st_mtime_ns:
            return None
        if not identity.get("sha256") or identity["sha256"] != _sha256(target):
            return None
        frame = pd.read_parquet(target)
        if set(_PANEL_COLUMNS) - set(frame.columns):
            return None
        frame = frame.loc[:, _PANEL_COLUMNS]
        result = (frame, metadata)
        _PANEL_FRAME_CACHE[key] = result
        return result
    except Exception:
        return None


def b1_panel_is_current(
    data_dir: str | Path,
    *,
    adjust: str = "qfq",
    params: dict[str, Any] | None = None,
) -> bool:
    """Check whether the full-market panel matches current local stock files."""
    root = Path(data_dir)
    cached = read_b1_panel_cache(root, adjust=adjust, params=params)
    if cached is None:
        return False
    metadata = cached[1]
    if metadata.get("requested_start") or metadata.get("requested_end"):
        return False
    code_inputs = metadata.get("code_inputs")
    if not isinstance(code_inputs, dict):
        return False
    try:
        current = {
            code: _source_stat(root, code, path)
            for code, path in _source_paths(root)
        }
    except OSError:
        return False
    if set(current) != set(code_inputs):
        return False
    return all(
        current[code]["path"] == record.get("path")
        and current[code]["size"] == record.get("size")
        and current[code]["mtime_ns"] == record.get("mtime_ns")
        and bool(record.get("coverage_start"))
        and bool(record.get("coverage_end"))
        for code, record in code_inputs.items()
    )


def _write_panel_and_meta(panel: pd.DataFrame, metadata: dict[str, Any], data_dir: Path) -> None:
    target = panel_path(data_dir)
    sidecar = meta_path(data_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    panel_fd, panel_tmp_name = tempfile.mkstemp(prefix=".b1_daily.", suffix=".parquet.tmp", dir=target.parent)
    meta_fd, meta_tmp_name = tempfile.mkstemp(prefix=".b1_daily.", suffix=".json.tmp", dir=target.parent)
    os.close(panel_fd)
    os.close(meta_fd)
    panel_tmp = Path(panel_tmp_name)
    meta_tmp = Path(meta_tmp_name)
    panel_backup = target.with_name(f".{target.name}.previous")
    meta_backup = sidecar.with_name(f".{sidecar.name}.previous")
    panel_moved = meta_moved = panel_published = meta_published = False
    try:
        panel.to_parquet(panel_tmp, index=False)
        panel_stat = panel_tmp.stat()
        metadata["panel_identity"] = {
            "size": panel_stat.st_size,
            "mtime_ns": panel_stat.st_mtime_ns,
            "sha256": _sha256(panel_tmp),
        }
        meta_tmp.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
        for code, record in metadata.get("code_inputs", {}).items():
            source_path = data_dir / record["path"]
            current = _source_stat(data_dir, code, source_path)
            if any(current[key] != record.get(key) for key in ("path", "size", "mtime_ns")):
                raise RuntimeError(f"B1行情源在面板发布前发生变化：{code}")
        if target.exists():
            os.replace(target, panel_backup)
            panel_moved = True
        if sidecar.exists():
            os.replace(sidecar, meta_backup)
            meta_moved = True
        os.replace(panel_tmp, target)
        panel_published = True
        os.replace(meta_tmp, sidecar)
        meta_published = True
    except BaseException:
        if panel_published:
            target.unlink(missing_ok=True)
        if meta_published:
            sidecar.unlink(missing_ok=True)
        if panel_moved and panel_backup.exists():
            os.replace(panel_backup, target)
        if meta_moved and meta_backup.exists():
            os.replace(meta_backup, sidecar)
        raise
    finally:
        panel_tmp.unlink(missing_ok=True)
        meta_tmp.unlink(missing_ok=True)
        if panel_published and meta_published:
            panel_backup.unlink(missing_ok=True)
            meta_backup.unlink(missing_ok=True)
    _PANEL_FRAME_CACHE.clear()
    _PANEL_MAPPING_CACHE.clear()


def build_b1_panel(
    data_dir: str | Path,
    *,
    start: str | None = None,
    end: str | None = None,
    window: int = B1_DEFAULTS["window"],
    ratio: float = B1_DEFAULTS["ratio"],
    min_days: int = B1_DEFAULTS["min_days"],
    j_max: float = B1_DEFAULTS["j_max"],
    pct_min: float = B1_DEFAULTS["pct_min"],
    pct_max: float = B1_DEFAULTS["pct_max"],
    max_codes: int | None = None,
    adjust: str = "qfq",
    progress: Callable[[int, int], None] | None = None,
) -> pd.DataFrame:
    """Compute the requested B1 panel from local full-prefix market history."""
    root = Path(data_dir)
    adjust_value = AdjustMode(adjust).value
    start = normalize_daily_date(start) if start else None
    end = normalize_daily_date(end) if end else None
    inputs = _source_paths(root)
    if max_codes is not None:
        inputs = inputs[: max(0, int(max_codes))]

    total = len(inputs)
    chunks: list[pd.DataFrame] = []
    code_inputs: dict[str, dict[str, Any]] = {}
    coverage_ranges: list[tuple[str, str]] = []
    started = time.time()
    store = MarketDataStore(root)
    market_data = DuckDBMarketData(store)
    with duckdb.connect(":memory:") as connection:
        for index, (code, source_path) in enumerate(inputs, start=1):
            if progress is not None and (index == 1 or index % 200 == 0 or index == total):
                progress(index, total)
            source_before = _source_stat(root, code, source_path)
            raw = market_data.history(
                asset_type=AssetType.STOCK,
                code=code,
                end_date=end,
                projection_fields=_B1_READ_FIELDS,
                adjust=adjust_value,
                connection=connection,
            )
            if raw.empty and end:
                source_dates = pd.read_parquet(source_path, columns=["trade_date"])
                if not source_dates.empty:
                    first_source_date = min(source_dates["trade_date"].map(normalize_daily_date))
                    if first_source_date > end:
                        source = _source_stat(root, code, source_path)
                        if source != source_before:
                            raise RuntimeError(f"B1行情源在读取期间发生变化：{code}")
                        code_inputs[code] = {
                            **source,
                            "coverage_start": "",
                            "coverage_end": "",
                        }
                        continue
            frame = _normalized_bars(raw, code)
            rows = compute_b1_rows(
                frame,
                window=window,
                ratio=ratio,
                min_days=min_days,
                j_max=j_max,
                pct_min=pct_min,
                pct_max=pct_max,
            )
            if start:
                rows = rows.loc[rows["trade_date"] >= str(start)]
            if end:
                rows = rows.loc[rows["trade_date"] <= str(end)]
            if not rows.empty:
                chunks.append(rows.assign(code=code)[_PANEL_COLUMNS])
            coverage_start, coverage_end = _coverage(frame["trade_date"], start=start, end=end)
            source = _source_stat(root, code, source_path)
            if source != source_before:
                raise RuntimeError(f"B1行情源在读取期间发生变化：{code}")
            code_inputs[code] = {
                **source,
                "coverage_start": coverage_start,
                "coverage_end": coverage_end,
            }
            if coverage_start and coverage_end:
                coverage_ranges.append((coverage_start, coverage_end))

    for code, source_path in inputs:
        if _source_stat(root, code, source_path) != {
            key: code_inputs[code][key] for key in ("path", "size", "mtime_ns")
        }:
            raise RuntimeError(f"B1行情源在面板生成期间发生变化：{code}")
    if progress is not None:
        progress(total, total)

    panel = (
        pd.concat(chunks, ignore_index=True)
        if chunks
        else pd.DataFrame(columns=_PANEL_COLUMNS)
    )
    panel = panel.sort_values(["trade_date", "score", "code"], ascending=[True, False, True]).reset_index(drop=True)
    rule_params = _params(
        window=window,
        ratio=ratio,
        min_days=min_days,
        j_max=j_max,
        pct_min=pct_min,
        pct_max=pct_max,
    )
    coverage_start = min((item[0] for item in coverage_ranges), default="")
    coverage_end = max((item[1] for item in coverage_ranges), default="")
    metadata: dict[str, Any] = {
        "version": PANEL_VERSION,
        "rules_version": B1_RULES_VERSION,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "elapsed_seconds": round(time.time() - started, 1),
        "codes_scanned": len(code_inputs),
        "rows": int(len(panel)),
        "days": int(panel["trade_date"].nunique()) if len(panel) else 0,
        "params": rule_params,
        "adjust": adjust_value,
        "coverage_start": coverage_start,
        "coverage_end": coverage_end,
        "requested_start": str(start or ""),
        "requested_end": str(end or ""),
        "code_inputs": code_inputs,
        "first_date": str(panel["trade_date"].min()) if len(panel) else "",
        "last_date": str(panel["trade_date"].max()) if len(panel) else "",
    }
    _write_panel_and_meta(panel, metadata, root)
    return panel


def load_b1_panel(
    data_dir: str | Path,
    *,
    adjust: str = "qfq",
    params: dict[str, Any] | None = None,
) -> dict[str, list[tuple[str, float]]]:
    """Read a current panel as ``{trade_date: [(code, score), ...]}``."""
    target = panel_path(data_dir)
    sidecar = meta_path(data_dir)
    if not target.is_file() or not sidecar.is_file():
        return {}
    try:
        key = _panel_cache_key(target, sidecar, AdjustMode(adjust).value, dict(B1_DEFAULTS if params is None else params))
    except OSError:
        return {}
    cached = _PANEL_MAPPING_CACHE.get(key)
    if cached is not None:
        return cached
    result = read_b1_panel_cache(data_dir, adjust=adjust, params=params)
    if result is None:
        return {}
    frame = result[0]
    mapping: dict[str, list[tuple[str, float]]] = {}
    for date, group in frame.groupby("trade_date", sort=False):
        mapping[str(date)] = sorted(
            ((str(code), float(score)) for code, score in zip(group["code"], group["score"])),
            key=lambda item: (-item[1], item[0]),
        )
    _PANEL_MAPPING_CACHE[key] = mapping
    return mapping


__all__ = [
    "B1_DEFAULTS",
    "PANEL_VERSION",
    "b1_panel_is_current",
    "build_b1_panel",
    "compute_b1_rows",
    "load_b1_panel",
    "meta_path",
    "panel_path",
    "read_b1_panel_cache",
    "to_qfq",
]
