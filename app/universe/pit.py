"""Point-in-time universe：按指定交易日还原「当天真实可选的股票池」。

为什么需要它：用今天的股票列表去回测 2015 年，等于提前知道了谁会活下来
（幸存者偏差），也把当时还没上市的票算进了候选。这里把三个维度按日期还原：

1. **上市/退市**：``list_date <= d`` 且（``delist_date`` 为空或 ``> d``）。
2. **是否 ST**：来自 ``namechange`` 的历史名称区间，名称里带 ``ST``/``*ST`` 即视为 ST。
3. **是否停牌**：来自 ``suspend_d`` 的停牌区间（可选，缺表时退化为「当天没有行情即停牌」）。

数据由 ``scripts/ingestion/build_universe.py`` 落成 parquet，读不到表时降级并给出 warning，
不会因为缺表直接 500。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date as date_type
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

UNIVERSE_DIR = "universe"
STOCK_BASIC_FILE = "stock_basic.parquet"
NAMECHANGE_FILE = "namechange.parquet"
SUSPEND_FILE = "suspend_d.parquet"


def normalize_date(value: str | date_type | pd.Timestamp | None) -> str:
    """把各种日期写法统一成 ``YYYYMMDD`` 字符串。"""
    if value is None:
        return ""
    if isinstance(value, date_type):
        return value.strftime("%Y%m%d")
    text = str(value).strip()
    if not text:
        return ""
    digits = "".join(ch for ch in text if ch.isdigit())
    return digits[:8]


def _as_int(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series.astype("string").str.replace(r"\D", "", regex=True), errors="coerce")


@dataclass(frozen=True)
class UniverseSnapshot:
    """某一天的股票池快照。"""

    trade_date: str
    codes: list[str]
    listed_count: int
    excluded_st: int = 0
    excluded_suspended: int = 0
    warnings: list[str] = field(default_factory=list)

    def to_dict(self, *, limit: int | None = None) -> dict[str, Any]:
        codes = self.codes if limit is None else self.codes[: max(limit, 0)]
        return {
            "trade_date": self.trade_date,
            "count": len(self.codes),
            "listed_count": self.listed_count,
            "excluded_st": self.excluded_st,
            "excluded_suspended": self.excluded_suspended,
            "codes": codes,
            "warnings": list(self.warnings),
        }


class PitUniverse:
    """按日期还原股票池。

    表全部可选：``stock_basic`` 决定上市/退市窗口（核心），``namechange`` 提供 ST 历史，
    ``suspend_d`` 提供停牌区间。缺表时对应维度自动跳过，并在 ``warnings`` 里说明。
    """

    def __init__(
        self,
        *,
        basic: pd.DataFrame | None,
        namechange: pd.DataFrame | None = None,
        suspend: pd.DataFrame | None = None,
        local_codes: Iterable[str] | None = None,
    ) -> None:
        self._basic = self._prepare_basic(basic)
        self._st_ranges = self._prepare_st(namechange)
        self._suspend = self._prepare_suspend(suspend)
        self._local = set(local_codes) if local_codes is not None else None

    # ---------- 构造 ----------

    @staticmethod
    def _prepare_basic(basic: pd.DataFrame | None) -> pd.DataFrame:
        if basic is None or basic.empty:
            return pd.DataFrame(columns=["code", "name", "list_date", "delist_date", "list_status"])
        frame = basic.copy()
        if "ts_code" in frame.columns and "code" not in frame.columns:
            frame = frame.rename(columns={"ts_code": "code"})
        for column in ("name", "list_status"):
            if column not in frame.columns:
                frame[column] = ""
        frame["code"] = frame["code"].astype(str).str.strip()
        frame["list_int"] = _as_int(frame["list_date"]) if "list_date" in frame else pd.NA
        frame["delist_int"] = _as_int(frame["delist_date"]) if "delist_date" in frame else pd.NA
        frame = frame[frame["code"] != ""]
        frame = frame.drop_duplicates(subset=["code"], keep="first")
        return frame.reset_index(drop=True)

    @staticmethod
    def _prepare_st(namechange: pd.DataFrame | None) -> dict[str, list[tuple[int, int]]]:
        ranges: dict[str, list[tuple[int, int]]] = {}
        if namechange is None or namechange.empty:
            return ranges
        frame = namechange.copy()
        if "ts_code" in frame.columns and "code" not in frame.columns:
            frame = frame.rename(columns={"ts_code": "code"})
        if "code" not in frame.columns or "name" not in frame.columns:
            return ranges
        names = frame["name"].astype(str)
        is_st = names.str.contains("ST", case=False, na=False)
        frame = frame[is_st]
        for row in frame.itertuples(index=False):
            code = str(getattr(row, "code", "")).strip()
            if not code:
                continue
            start = _single_date(getattr(row, "start_date", None))
            end = _single_date(getattr(row, "end_date", None)) or 99991231
            ranges.setdefault(code, []).append((start, end))
        return ranges

    @staticmethod
    def _prepare_suspend(suspend: pd.DataFrame | None) -> dict[str, list[tuple[int, int]]]:
        ranges: dict[str, list[tuple[int, int]]] = {}
        if suspend is None or suspend.empty:
            return ranges
        frame = suspend.copy()
        if "ts_code" in frame.columns and "code" not in frame.columns:
            frame = frame.rename(columns={"ts_code": "code"})
        if "code" not in frame.columns or "trade_date" not in frame.columns:
            return ranges
        for row in frame.itertuples(index=False):
            code = str(getattr(row, "code", "")).strip()
            day = _single_date(getattr(row, "trade_date", None))
            if code and day:
                ranges.setdefault(code, []).append((day, day))
        return ranges

    @classmethod
    def from_dir(cls, data_dir: str | Path, *, local_codes: Iterable[str] | None = None) -> "PitUniverse":
        base = Path(data_dir) / UNIVERSE_DIR
        return cls(
            basic=_read_parquet(base / STOCK_BASIC_FILE),
            namechange=_read_parquet(base / NAMECHANGE_FILE),
            suspend=_read_parquet(base / SUSPEND_FILE),
            local_codes=local_codes,
        )

    # ---------- 查询 ----------

    @property
    def has_basic(self) -> bool:
        return not self._basic.empty

    @property
    def total_codes(self) -> int:
        return int(len(self._basic))

    def name_of(self, code: str) -> str:
        """返回股票在基础表里的名称（退市股也保留原名）。"""
        if self._basic.empty:
            return ""
        rows = self._basic[self._basic["code"] == str(code)]
        if rows.empty:
            return ""
        value = rows.iloc[0].get("name")
        return "" if value is None else str(value)

    def is_listed(self, code: str, trade_date: str) -> bool:
        day = _single_date(trade_date)
        row = self._basic.loc[self._basic["code"] == str(code).strip()]
        if row.empty:
            return False
        return _listed(row.iloc[0], day)

    def is_st(self, code: str, trade_date: str) -> bool:
        day = _single_date(trade_date)
        return any(start <= day <= end for start, end in self._st_ranges.get(str(code).strip(), []))

    def is_suspended(self, code: str, trade_date: str) -> bool:
        day = _single_date(trade_date)
        return any(start <= day <= end for start, end in self._suspend.get(str(code).strip(), []))

    def codes_as_of(
        self,
        trade_date: str,
        *,
        exclude_st: bool = True,
        exclude_suspended: bool = True,
        local_only: bool = False,
    ) -> UniverseSnapshot:
        day_text = normalize_date(trade_date)
        day = _single_date(day_text)
        warnings: list[str] = []
        if not self.has_basic:
            warnings.append("缺少 universe/stock_basic.parquet，请先跑 scripts/ingestion/build_universe.py")
            return UniverseSnapshot(trade_date=day_text, codes=[], listed_count=0, warnings=warnings)

        frame = self._basic
        listed = frame.apply(lambda row: _listed(row, day), axis=1)
        listed_frame = frame[listed]
        listed_count = int(len(listed_frame))

        excluded_st = 0
        if exclude_st:
            if not self._st_ranges:
                warnings.append("没有 namechange 表，ST 过滤未生效（历史 ST 无法还原）")
            else:
                mask = listed_frame["code"].map(lambda code: not self.is_st(code, day))
                excluded_st = int((~mask).sum())
                listed_frame = listed_frame[mask]

        excluded_suspended = 0
        if exclude_suspended and self._suspend:
            mask = listed_frame["code"].map(lambda code: not self.is_suspended(code, day))
            excluded_suspended = int((~mask).sum())
            listed_frame = listed_frame[mask]

        if local_only and self._local is not None:
            listed_frame = listed_frame[listed_frame["code"].isin(self._local)]

        codes = sorted(listed_frame["code"].astype(str).tolist())
        return UniverseSnapshot(
            trade_date=day_text,
            codes=codes,
            listed_count=listed_count,
            excluded_st=excluded_st,
            excluded_suspended=excluded_suspended,
            warnings=warnings,
        )

    def coverage(self) -> dict[str, Any]:
        return {
            "stock_basic_rows": int(len(self._basic)),
            "namechange_codes": len(self._st_ranges),
            "suspend_codes": len(self._suspend),
            "has_basic": self.has_basic,
        }


def _listed(row: pd.Series, day: int) -> bool:
    if not day:
        return False
    list_int = row.get("list_int")
    delist_int = row.get("delist_int")
    if pd.isna(list_int):
        return False
    if int(list_int) > day:
        return False
    if not pd.isna(delist_int) and int(delist_int) <= day:
        return False
    return True


def _single_date(value: Any) -> int:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return 0
    text = normalize_date(value)
    try:
        return int(text)
    except (TypeError, ValueError):
        return 0


def _read_parquet(path: Path) -> pd.DataFrame | None:
    if not path.exists():
        return None
    try:
        return pd.read_parquet(path)
    except (OSError, ValueError):
        return None


@lru_cache(maxsize=8)
def _cached(path_text: str) -> pd.DataFrame | None:
    return _read_parquet(Path(path_text))
