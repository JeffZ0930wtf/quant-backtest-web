"""按指定日期做截面选股（对应 CONTRACT §11）。

设计要点：
- **纯函数**：结果只取决于 ``(as_of, expression, 参数, 数据快照)``，同一天调用两次结果相同。
- **不偷看未来**：表达式里的 MA/EMA/STD/REF/ROC 等只依赖历史，所以「整段算完再取 as_of 那天的值」
  与「截断到 as_of 再算」完全等价；测试里用一条只在 as_of 之后才有数据的股票验证这一点。
- **返回记录而不是代码**：``code/name/score/rank`` + 需要的字段，条数随条件变化。
- **可交易性**：默认剔除停牌与一字涨停（买不进），``tradable=False`` 可放开。
"""

from __future__ import annotations

import inspect

from collections import OrderedDict
import re
from datetime import datetime
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

import pandas as pd

from app.indicators.expression import ExpressionError, compute, is_boolean_expression
from app.screener.presets import POST_FILTERS, ScreenPreset, get_preset
from app.universe import board as board_mod
from app.universe.pit import PitUniverse, normalize_date

#: 选股默认使用的股票池
DEFAULT_UNIVERSE = "all_a"

#: 单次最多返回多少条（只是保护上限：全 A 也就 6000 只左右，默认不截断）
MAX_ROWS = 20000

#: 结果缓存条数
RESULT_CACHE_SIZE = 64

#: order_by 里可以直接引用的行情列；其它名字按表达式处理
BASE_FIELDS = {"open", "high", "low", "close", "volume", "amount", "turnover_rate", "pct_chg"}

BAR_FIELDS = ("open", "high", "low", "close", "volume", "amount")


@dataclass(frozen=True)
class ScreenRow:
    code: str
    name: str
    score: Optional[float]
    rank: int
    fields: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "code": self.code,
            "name": self.name,
            "score": None if self.score is None else round(float(self.score), 6),
            "rank": self.rank,
        }
        payload.update(self.fields)
        return payload


@dataclass
class ScreenResult:
    as_of: str
    expression: str
    universe: str
    scanned: int
    count: int
    rows: List[ScreenRow]
    warnings: List[str] = field(default_factory=list)
    data_version: str = ""
    cached: bool = False
    preset: Optional[str] = None
    board_summary: Dict[str, int] = field(default_factory=dict)

    @property
    def codes(self) -> List[str]:
        return [row.code for row in self.rows]

    def to_dict(self, limit: Optional[int] = None) -> Dict[str, Any]:
        rows = self.rows if limit is None else self.rows[: max(0, limit)]
        return {
            "as_of": self.as_of,
            "expression": self.expression,
            "preset": self.preset,
            "universe": self.universe,
            "scanned": self.scanned,
            "count": self.count,
            "data_version": self.data_version,
            "warnings": list(self.warnings),
            "board_summary": dict(self.board_summary),
            "rows": [row.to_dict() for row in rows],
        }


ORDER_BY_PATTERN = re.compile(r"^\s*(.+?)\s+(asc|desc|ascending|descending)\s*$", re.IGNORECASE)


def parse_order_by(text: Optional[str]) -> tuple:
    """``"roc20 desc"`` / ``"ROC(close,20) desc"`` / ``"amount"`` → ``(字段或表达式, 是否降序)``。"""
    if not text:
        return ("score", True)
    raw = str(text).strip()
    match = ORDER_BY_PATTERN.match(raw)
    if match:
        field_name = match.group(1).strip()
        descending = match.group(2).lower() in ("desc", "descending")
        return (field_name, descending)
    return (raw, True)


def _as_float(value: Any) -> Optional[float]:
    try:
        if value is None:
            return None
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    return number


class PanelScreener:
    """在一批日线上做截面筛选。

    参数
    ----
    data_dir:
        行情根目录（``data/stock/daily/code=XXXX/data.parquet``）。给了它就会自己读盘。
    loader:
        自定义取数函数 ``loader(code) -> DataFrame | None``，测试或外部数据源用。
    pit:
        :class:`PitUniverse`，用于 ``universe="all_a"``。不给时只用本地有数据的股票。
    """

    def __init__(
        self,
        data_dir: Optional[str | Path] = None,
        *,
        loader: Optional[Callable[[str], Optional[pd.DataFrame]]] = None,
        pit: Optional[PitUniverse] = None,
        max_codes: Optional[int] = None,
    ) -> None:
        self.data_dir = Path(data_dir) if data_dir else None
        self.loader = loader
        self.pit = pit
        self.max_codes = max_codes
        self._frames: Dict[str, Optional[pd.DataFrame]] = {}
        self._series: Dict[tuple, Optional[pd.Series]] = {}
        self._results: "OrderedDict[tuple, ScreenResult]" = OrderedDict()
        self._names: Dict[str, str] = {}
        self._local_codes: Optional[List[str]] = None

    # ------------------------------------------------------------------ 数据
    def name_of(self, code: str) -> str:
        if code in self._names:
            return self._names[code]
        name = code
        if self.pit is not None:
            try:
                name = self.pit.name_of(code) or code
            except AttributeError:  # 老版本 PIT 没有 name_of
                name = code
        self._names[code] = name
        return name

    def local_codes(self) -> List[str]:
        if self._local_codes is not None:
            return self._local_codes
        codes: List[str] = []
        if self.data_dir is not None:
            root = Path(self.data_dir) / "stock" / "daily"
            if root.exists():
                for child in root.iterdir():
                    if not child.is_dir() or not child.name.startswith("code="):
                        continue
                    code = child.name[len("code=") :]
                    if (child / "data.parquet").exists():
                        codes.append(code)
        if self.loader is not None:
            try:
                extra = getattr(self.loader, "codes", None)
            except Exception:  # pragma: no cover - 防御
                extra = None
            if extra:
                codes = sorted(set(codes) | set(extra))
        codes.sort()
        if self.max_codes:
            codes = codes[: self.max_codes]
        self._local_codes = codes
        return codes

    def frame(self, code: str) -> Optional[pd.DataFrame]:
        if code in self._frames:
            return self._frames[code]
        frame: Optional[pd.DataFrame] = None
        if self.loader is not None:
            frame = self.loader(code)
        elif self.data_dir is not None:
            path = Path(self.data_dir) / "stock" / "daily" / f"code={code}" / "data.parquet"
            if path.exists():
                raw = pd.read_parquet(path)
                frame = _normalize_frame(raw)
        if frame is not None:
            frame = _normalize_frame(frame)
        self._frames[code] = frame
        return frame

    @property
    def data_version(self) -> str:
        return f"local:{len(self.local_codes())}"

    # -------------------------------------------------------------- 表达式
    def series(self, code: str, expression: str, params: Optional[Dict[str, Any]] = None) -> Optional[pd.Series]:
        key = (code, expression, tuple(sorted((params or {}).items())))
        if key in self._series:
            return self._series[key]
        frame = self.frame(code)
        series: Optional[pd.Series] = None
        if frame is not None and len(frame) > 0:
            try:
                fields = getattr(self.loader, "expression_fields", ())
                values = compute(expression, frame, params, declared_fields=fields)
                series = pd.Series(values.to_numpy(), index=frame["trade_date"].astype(str))
            except ExpressionError:
                raise
            except Exception:  # pragma: no cover - 单只股票算不出来不应打断整批
                series = None
        self._series[key] = series
        return series

    def value_at(
        self,
        code: str,
        expression: str,
        as_of: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> Optional[float]:
        series = self.series(code, expression, params)
        if series is None or len(series) == 0:
            return None
        window = series.loc[:as_of]
        if len(window) == 0:
            return None
        value = window.iloc[-1]
        return _as_float(value)

    # ---------------------------------------------------------------- 选股
    def universe_codes(
        self,
        universe: Any = DEFAULT_UNIVERSE,
        *,
        as_of: str,
        exclude_st: bool = True,
        exclude_suspended: bool = True,
    ) -> tuple:
        """返回 ``(codes, warnings)``。"""
        warnings: List[str] = []
        local = set(self.local_codes())
        if isinstance(universe, (list, tuple, set)):
            requested = [str(item) for item in universe]
            codes = [code for code in requested if not local or code in local]
            missing = len(requested) - len(codes)
            if missing:
                warnings.append(f"{missing} 只标的不在本地行情里，已跳过")
            return codes, warnings
        if str(universe) == "local":
            return sorted(local), warnings
        if self.pit is None:
            warnings.append("没有股票基础信息表，只能使用本地已有行情的股票")
            return sorted(local), warnings
        snapshot = self.pit.codes_as_of(
            as_of,
            exclude_st=exclude_st,
            exclude_suspended=exclude_suspended,
            local_only=False,
        )
        warnings.extend(snapshot.warnings)
        codes = [code for code in snapshot.codes if code in local]
        if snapshot.listed_count and len(codes) < snapshot.listed_count:
            warnings.append(
                f"当时在市 {snapshot.listed_count} 只，本地只有 {len(codes)} 只的日线，"
                "可先跑 `python scripts/ingestion/sync_all_a.py` 补数据"
            )
        return codes, warnings

    def screen(
        self,
        as_of: str,
        expression: str,
        *,
        universe: Any = DEFAULT_UNIVERSE,
        order_by: Optional[str] = None,
        limit: Optional[int] = None,
        params: Optional[Dict[str, Any]] = None,
        exclude_st: bool = True,
        exclude_suspended: bool = True,
        tradable: bool = True,
        fields: Optional[Sequence[str]] = None,
        boards: Optional[Sequence[str]] = None,
        exclude_boards: Optional[Sequence[str]] = None,
        preset: Optional[str] = None,
        progress: Optional[Callable[[int, int], None]] = None,
        use_cache: bool = True,
    ) -> ScreenResult:
        day = normalize_date(as_of)
        if not day or len(day) != 8 or not day.isdigit():
            raise ValueError("as_of 必须形如 20200302 或 2020-03-02")
        try:
            datetime.strptime(day, "%Y%m%d")
        except ValueError as exc:
            raise ValueError(f"as_of 不是合法日期：{as_of}") from exc
        wanted_boards = board_mod.normalize_boards(boards)
        unwanted_boards = board_mod.normalize_boards(exclude_boards)
        preset_obj: Optional[ScreenPreset] = get_preset(preset) if preset else None
        post_filter = None
        post_kwargs: Dict[str, Any] = {}
        if preset_obj is not None:
            expression = preset_obj.expression
            if preset_obj.post_filter:
                post_filter = POST_FILTERS.get(preset_obj.post_filter)
                if post_filter is None:
                    raise ValueError(
                        f"选股规则 {preset_obj.key} 依赖的后置条件 {preset_obj.post_filter} 未实现"
                    )
                # 只把后置函数真正接收的参数传进去（defaults 里还有给表达式用的 j_max 之类）
                allowed = set(inspect.signature(post_filter).parameters) - {"frame", "day"}
                post_kwargs = {name: value for name, value in preset_obj.defaults.items() if name in allowed}
                if params:
                    for name in list(post_kwargs):
                        if name in params:
                            post_kwargs[name] = params[name]
        expr_params: Dict[str, Any] = dict(preset_obj.defaults) if preset_obj is not None else {}
        if params:
            expr_params.update(params)
        key = (
            preset_obj.key if preset_obj else None,
            day,
            expression,
            str(universe),
            tuple(sorted(wanted_boards)) if wanted_boards else (),
            tuple(sorted(unwanted_boards)) if unwanted_boards else (),
            order_by or "",
            int(limit) if limit is not None else -1,
            bool(exclude_st),
            bool(exclude_suspended),
            bool(tradable),
            tuple(fields or ()),
            tuple(sorted((params or {}).items())),
        )
        if use_cache and key in self._results:
            cached = self._results[key]
            self._results.move_to_end(key)
            result = ScreenResult(
                as_of=cached.as_of,
                expression=cached.expression,
                universe=cached.universe,
                scanned=cached.scanned,
                count=cached.count,
                rows=list(cached.rows),
                warnings=list(cached.warnings),
                data_version=cached.data_version,
                cached=True,
                preset=cached.preset,
            )
            return result

        codes, warnings = self.universe_codes(
            universe,
            as_of=day,
            exclude_st=exclude_st,
            exclude_suspended=exclude_suspended,
        )
        if wanted_boards or unwanted_boards:
            codes = [
                code
                for code in codes
                if board_mod.matches(code, wanted_boards)
                and not (unwanted_boards and board_mod.classify(code) in unwanted_boards)
            ]
        wanted_fields = list(fields or ("close", "amount"))
        sort_field, descending = parse_order_by(order_by)
        sort_expression = sort_field not in BASE_FIELDS and sort_field not in ("score", "rank")
        rows: List[ScreenRow] = []
        scanned = 0
        filter_mode = is_boolean_expression(expression)
        total_codes = len(codes)
        if progress is not None:
            progress(0, total_codes)
        for index, code in enumerate(codes, start=1):
            if progress is not None and index % 25 == 0:
                progress(index, total_codes)
            frame = self.frame(code)
            if frame is None or len(frame) == 0:
                continue
            scanned += 1
            bar = _row_at(frame, day)
            if bar is None:
                if exclude_suspended:
                    continue
                bar = _last_row_before(frame, day)
                if bar is None:
                    continue
            if exclude_suspended:
                volume = _as_float(bar.get("volume"))
                if volume is not None and volume <= 0:
                    continue
            if tradable and _is_one_price_limit_up(bar, _prev_close(frame, day)):
                continue
            try:
                score = self.value_at(code, expression, day, expr_params)
            except ExpressionError:
                raise
            if score is None:
                continue
            if filter_mode and not score:
                continue
            if post_filter is not None:
                extra_score = post_filter(frame, day, **post_kwargs)
                if extra_score is None:
                    continue
                score = extra_score
            payload: Dict[str, Any] = {"board": board_mod.classify(code)}
            for field_name in wanted_fields:
                value = bar.get(field_name)
                payload[field_name] = None if value is None else round(float(value), 6)
            if sort_expression:
                # 排序键本身也可以是一个表达式，例如 order_by="ROC(close,20) desc"
                extra = self.value_at(code, sort_field, day, expr_params)
                payload[sort_field] = None if extra is None else round(float(extra), 6)
            rows.append(
                ScreenRow(
                    code=code,
                    name=self.name_of(code),
                    score=score,
                    rank=0,
                    fields=payload,
                )
            )

        rows.sort(
            key=lambda row: (
                _sort_value(row, sort_field) is None,
                -_sort_value(row, sort_field) if descending else _sort_value(row, sort_field),
                row.code,
            )
        )
        for index, row in enumerate(rows):
            object.__setattr__(row, "rank", index + 1)
        total = len(rows)
        cap = MAX_ROWS if limit is None else max(0, min(int(limit), MAX_ROWS))
        rows = rows[:cap]

        summary: Dict[str, int] = {}
        for code in codes:
            key_name = board_mod.classify(code)
            summary[key_name] = summary.get(key_name, 0) + 1
        result = ScreenResult(
            as_of=day,
            expression=expression,
            universe=str(universe),
            scanned=scanned,
            count=total,
            rows=rows,
            warnings=warnings,
            data_version=self.data_version,
            board_summary=summary,
            preset=preset_obj.key if preset_obj else None,
        )
        if use_cache:
            self._results[key] = result
            self._results.move_to_end(key)
            while len(self._results) > RESULT_CACHE_SIZE:
                self._results.popitem(last=False)
        return result

    def clear(self) -> None:
        self._frames.clear()
        self._series.clear()
        self._results.clear()
        self._local_codes = None


# ------------------------------------------------------------------ 工具函数
def _normalize_frame(frame: pd.DataFrame) -> pd.DataFrame:
    data = frame.copy()
    if "trade_date" in data.columns:
        data["trade_date"] = data["trade_date"].astype(str).str.replace("-", "", regex=False)
        data = data.sort_values("trade_date").reset_index(drop=True)
    else:
        index_name = data.index.name or ""
        data = data.reset_index()
        column = "trade_date" if "trade_date" in data.columns else index_name or "index"
        data = data.rename(columns={column: "trade_date"})
        data["trade_date"] = data["trade_date"].astype(str).str.replace("-", "", regex=False)
        data = data.sort_values("trade_date").reset_index(drop=True)
    return data


def _row_at(frame: pd.DataFrame, day: str) -> Optional[Dict[str, Any]]:
    dates = frame["trade_date"].to_numpy()
    position = _bisect(dates, day)
    if position is None:
        return None
    return frame.iloc[position].to_dict()


def _last_row_before(frame: pd.DataFrame, day: str) -> Optional[Dict[str, Any]]:
    dates = frame["trade_date"].to_numpy()
    position = _bisect(dates, day, exact=False)
    if position is None:
        return None
    return frame.iloc[position].to_dict()


def _bisect(dates, day: str, exact: bool = True) -> Optional[int]:
    low, high = 0, len(dates) - 1
    found = None
    while low <= high:
        mid = (low + high) // 2
        if dates[mid] == day:
            found = mid
            break
        if dates[mid] < day:
            low = mid + 1
        else:
            high = mid - 1
    if exact:
        return found
    if found is not None:
        return found
    return high if high >= 0 else None


def _prev_close(frame: pd.DataFrame, day: str) -> Optional[float]:
    dates = frame["trade_date"].to_numpy()
    position = _bisect(dates, day)
    if position is None or position == 0:
        return None
    return _as_float(frame.iloc[position - 1].get("close"))


def _is_one_price_limit_up(bar: Dict[str, Any], prev_close: Optional[float]) -> bool:
    high, low = _as_float(bar.get("high")), _as_float(bar.get("low"))
    if high is None or low is None or prev_close in (None, 0):
        return False
    if abs(high - low) > 1e-9:
        return False
    return (high / prev_close - 1.0) >= 0.095


def _sort_value(row: ScreenRow, field_name: str) -> Optional[float]:
    if field_name in ("score", "rank"):
        return row.score if field_name == "score" else float(row.rank)
    return _as_float(row.fields.get(field_name))


def allocate_weights(
    rows: Iterable[Dict[str, Any]],
    *,
    method: str = "equal",
    max_holdings: Optional[int] = None,
    max_weight: Optional[float] = None,
    min_weight: Optional[float] = None,
) -> Dict[str, float]:
    """把候选记录换算成目标权重（CONTRACT §11.4）。"""
    items = [dict(row) for row in rows]
    if not items:
        return {}
    if max_holdings is not None and max_holdings > 0:
        items = items[: int(max_holdings)]
    method = (method or "equal").lower()
    if method == "equal":
        raw = [1.0 for _ in items]
    elif method == "score":
        raw = [max(0.0, float(row.get("score") or 0.0)) for row in items]
        if sum(raw) <= 0:
            raw = [1.0 for _ in items]
    elif method == "amount":
        raw = [max(0.0, float(row.get("amount") or 0.0)) for row in items]
        if sum(raw) <= 0:
            raw = [1.0 for _ in items]
    else:
        raise ValueError(f"不支持的分配方式：{method}（可用 equal / score / amount）")
    total = sum(raw)
    weights = {str(row["code"]): value / total for row, value in zip(items, raw)}
    if min_weight is not None:
        kept = {code: weight for code, weight in weights.items() if weight >= float(min_weight)}
        if kept:
            scale = sum(kept.values())
            weights = {code: weight / scale for code, weight in kept.items()}
    if max_weight is not None:
        cap = float(max_weight)
        weights = {code: min(weight, cap) for code, weight in weights.items()}
    return weights


_SCREENER_CACHE: Dict[str, Any] = {}


def build_screener(data_dir: Optional[str | Path]) -> PanelScreener:
    """按数据目录构造（并缓存）一个选股器；股票基础表变了会自动重建。"""
    from app.universe.pit import PitUniverse

    root = str(data_dir or "")
    if not root:
        return PanelScreener(None)
    basic = Path(root) / "universe" / "stock_basic.parquet"
    stamp = basic.stat().st_mtime if basic.exists() else 0.0
    key = f"{root}|{stamp}"
    cached = _SCREENER_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        pit = PitUniverse.from_dir(root)
    except Exception:  # pragma: no cover - 基础表坏了也不该让回测挂掉
        pit = None
    screener = PanelScreener(root, pit=pit)
    _SCREENER_CACHE.clear()
    _SCREENER_CACHE[key] = screener
    return screener
