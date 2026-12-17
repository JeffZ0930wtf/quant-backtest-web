"""Read the immutable files selected by one atomic universe catalog."""

from __future__ import annotations

from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import re

import pandas as pd

from app.universe.timeline import ReferenceData, Valuation, compile_pool


def after(day, days=1):
    return (datetime.strptime(day, "%Y%m%d") + timedelta(days=days)).strftime("%Y%m%d")


def catalog(data_dir: Path):
    path = data_dir / "universe/pit/catalog.json"
    return json.loads(path.read_text(encoding="utf-8"))["sources"] if path.is_file() else {}


def read_source(data_dir, entry):
    digest = entry["sha256"]
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("标的池版本号无效")
    path = data_dir / "universe/pit/objects" / (digest + ".parquet")
    if sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError("标的池数据与登记版本不符，请重新同步")
    return pd.read_parquet(path)


def requested_sources(requirements):
    keys = {key for pool in requirements.pools for key in compile_pool(pool.expression) if ":" in key}
    return keys | {"valuation:" + code for code in requirements.valuation_indices}


def _source(key):
    kind, _, code = key.partition(":")
    return "all:" + kind if kind in ("index", "stock", "etf") else key


def describe(data_dir, requirements, end_date=None):
    entries = catalog(data_dir)
    notices = []
    for key in sorted({_source(k) for k in requested_sources(requirements)}):
        if key not in entries:
            raise ValueError(f"缺少历史数据 {key}，请先同步标的池与指数估值")
        entry = entries[key]
        if end_date and str(end_date) < entry["first"] and not key.startswith("tracking:"):
            raise ValueError(f"{key} 在回测结束日前无可用记录，最早可用日 {entry['first']}")
        notices.append({"code": "reference_coverage", "message":
                        f"{key} · {entry['label']}，最早可用 {entry['first']}，资料截至 {entry['last']}。"
                        + entry["note"]})
    return notices


def _monthly(data, source, frame):
    old = set()
    expires = None
    for day, group in frame.groupby("trade_date", sort=True):
        start = group.available_at.max()
        if expires and expires < start:
            data.events[expires].extend((source, x, -1) for x in sorted(old))
            old.clear()
        new = {"stock:" + code for code in group.con_code}
        data.events[start].extend((source, x, -1) for x in sorted(old - new))
        data.events[start].extend((source, x, 1) for x in sorted(new - old))
        old = new
        expires = after(day, 46)
    if expires:
        data.events[expires].extend((source, x, -1) for x in sorted(old))


def prepare_references(data_dir, requirements, identities):
    data = ReferenceData(requirements.pools)
    sources = requested_sources(requirements)
    if not sources:
        return data
    entries = catalog(data_dir)
    versions = dict(requirements.reference_versions)
    frames = {}
    for key in sorted(sources):
        source = _source(key)
        entry = entries.get(source)
        if not entry:
            raise ValueError(f"缺少历史数据 {source}，请先同步标的池与指数估值")
        if source in versions:
            entry = {**entry, "sha256": versions[source]}
        if source not in frames:
            frames[source] = read_source(data_dir, entry)
            identities.append({"source": "universe", "kind": source.partition(":")[0], "asset": source,
                               "path": "universe/pit/objects/" + entry["sha256"] + ".parquet",
                               "sha256": entry["sha256"], "rows": len(frames[source]),
                               "precision": entry["note"]})
        frame = frames[source]
        if key.startswith("valuation:"):
            def number(v):
                return None if pd.isna(v) else float(v)
            rows = tuple(Valuation(r.trade_date, r.available_at, number(r.pe), number(r.pe_ttm), number(r.pb))
                         for r in frame.itertuples())
            data.valuations[key.split(":")[1]] = ([r.available_at for r in rows], rows)
        elif key.startswith("members:"):
            _monthly(data, key, frame)
        else:
            if key != source:
                frame = frame[frame.asset == key]
                if frame.empty:
                    raise ValueError(f"缺少上市或发布记录 {key}")
            for r in frame.itertuples():
                if source == "all:etf":
                    data.listed_from[r.asset] = min(data.listed_from.get(r.asset, r.effective_from), r.effective_from)
                data.interval(key, r.asset, r.effective_from, r.available_at, r.effective_to, r.removed_at)
    return data
