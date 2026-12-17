"""Optional index of canonical stock sessions, versioned against each daily file."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import tempfile
from zipfile import BadZipFile

import numpy as np

from app.backtest.data import normalize_daily_date
from app.market.input_providers.warehouse import PinnedFile, read_batch, read_dates


_INDEX = Path("indexes/stock-sessions-v1.npz")


@dataclass
class CalendarIndex:
    tokens: np.ndarray
    rows: dict[str, tuple[tuple[int, ...], np.ndarray]]

    @classmethod
    def open(cls, directory: Path) -> CalendarIndex:
        """Each reader holds one generation. A missing or broken cache is a miss."""
        try:
            with np.load(directory / _INDEX, allow_pickle=False) as saved:
                tokens = saved["tokens"].astype(object)
                offsets, values = saved["offsets"], saved["values"]
                keys, stamps = saved["keys"].tolist(), saved["versions"].tolist()
            if (len(keys) != len(stamps) or len(offsets) != len(keys) + 1 or offsets[0] != 0
                    or offsets[-1] != len(values) or (np.diff(offsets) < 0).any()
                    or (values.size and values.max() >= len(tokens))):
                raise ValueError("invalid session index")
            rows = {key: (tuple(stamps[i]), values[offsets[i]:offsets[i+1]]) for i, key in enumerate(keys)}
            return cls(tokens, rows)
        except (OSError, BadZipFile, EOFError, KeyError, ValueError, IndexError):
            return cls(np.empty(0, dtype=object), {})

    def lookup(self, key: str, pinned: PinnedFile) -> np.ndarray | None:
        row = self.rows.get(key)
        if row is None or row[0] != pinned.version:
            return None
        pinned.check()
        return row[1]


def refresh_calendar_index(directory: Path) -> dict[str, int]:
    """Reuse unchanged segments, append new day tokens and publish one atomic file."""
    path = directory / _INDEX
    files = {
        "stock:" + p.parent.name.removeprefix("code="): PinnedFile.pin(p)
        for p in sorted((directory / "stock/daily").glob("code=*/data.parquet"))
    }
    if not files:
        return {"indexed": 0, "scanned": 0}
    index = CalendarIndex.open(directory)
    codes = {date: i for i, date in enumerate(index.tokens)}
    rows = {}
    changed = []
    for key, pinned in files.items():
        segment = index.lookup(key, pinned)
        if segment is None:
            changed.append(key)
        else:
            rows[key] = segment
    stats = {"indexed": len(rows), "scanned": len(changed)}
    if not changed and len(rows) == len(index.rows):
        return stats

    for key, dates in zip(changed, read_batch(changed, lambda key: read_dates(files[key]))):
        # Noncanonical or duplicate input must take the original scope-aware validation path.
        if not dates or dates != sorted(set(dates)) or not all(isinstance(day, str) for day in dates):
            continue
        unseen = set(dates).difference(codes)
        if any(normalize_daily_date(day) != day for day in unseen):
            continue
        for day in sorted(unseen):
            codes[day] = len(codes)
        rows[key] = np.fromiter(map(codes.__getitem__, dates), dtype=np.uint32, count=len(dates))

    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temporary = Path(tmp.name)
    try:
        with temporary.open("wb") as out:
            np.savez_compressed(
                out, tokens=np.asarray(list(codes), dtype=str), keys=np.asarray(list(rows), dtype=str),
                versions=np.asarray([files[key].version for key in rows], dtype=np.uint64),
                offsets=np.cumsum([0, *map(len, rows.values())], dtype=np.int64),
                values=np.concatenate(list(rows.values())) if rows else np.empty(0, dtype=np.uint32),
            )
        for key in rows:
            files[key].check()
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    stats["indexed"] = len(rows)
    return stats
