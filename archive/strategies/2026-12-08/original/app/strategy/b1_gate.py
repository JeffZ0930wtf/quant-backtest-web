"""B1 选股 + 0AMV 闸门 的轮动策略（``b1-gate``）。

规则（用户 2026-12-02 确认版）
--------------------------------
组合层（0AMV 闸门）

* 开闸：0AMV 单日涨幅 ≥ ``entry_threshold``，或「两日累计 ≥ ``entry_threshold`` 且当日 ≥ ``entry_floor``」；
* 关闸：0AMV 收盘 < ``MA(amv, ma_window)``，或单日跌幅 ≤ ``amv_stop``（**不含**持仓峰值回撤那条）；
* 关闸后已持仓的个股继续按个股规则走完，卖出后不补仓；再次开闸才恢复选股。

个股层

* 开闸期间每天取当日 B1 名单，**随机取 3 只、各 1/3 仓位**（尾盘收盘价买入）；
* 离场三条（都是收盘价成交，先触发先走）：
  1. 买入后第 ``hold_days`` 个交易日收盘累计涨幅 < ``min_gain``%（涨到过就永久解除）；
  2. 连续 2 个交易日收盘跌破「知行多空线」黄线；
  3. 放巨量大阴线：成交量 ≥ ``big_vol_mult`` × 5 日均量 且 当日跌幅 ≤ ``big_drop``%；
* 个股离场后若闸门仍开，**当天**继续选股补位。

口径：不复权收盘价/成交量（与网页选股一致），买卖各 ``cost_bps`` 费用，整手。
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, fields
from pathlib import Path as _Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from app.backtest.metrics import MetricsInput, compute_metrics, drawdown_series
from app.core.config import get_settings
from app.market.scope import AssetRef, AssetType, MarketScope
from app.screener.b1_panel import load_b1_panel
from app.strategy.amv import (
    DEFAULT_AMV_PATH,
    DEFAULT_CALENDAR_PATH,
    DEFAULT_INITIAL_CASH,
    load_amv_series,
)
from app.strategy.base import (
    BaseStrategy,
    EquityPoint,
    PerformanceMetrics,
    StrategyContext,
    StrategyResult,
    TradeRecord,
)

PARAMETER_DEFAULTS: Dict[str, Any] = {
    "initial_cash": DEFAULT_INITIAL_CASH,
    "max_positions": 3,
    "hold_days": 999,
    "min_gain": 3.0,
    "stop_loss": 10.0,
    "exclude_st": True,
    "big_vol_mult": 2.0,
    "big_drop": 0.0,
    "white_trim": True,
    "readd_on_signal": True,
    "shadow_exit": True,
    "shadow_bear_trim": 0.6667,
    "shadow_vol_mult": 2.0,
    "shadow_range_min": 6.0,
    "shadow_shadow_min": 2.0,
    "shadow_body_ratio": 0.45,
    "shadow_high_ratio": 0.97,
    "entry_threshold": 4.0,
    "entry_floor": 2.0,
    "amv_stop": -2.3,
    "two_day_exit": 0.0,
    "two_day_floor": 0.0,
    "mv_min": 0.0,
    "mv_max": 1e9,
    "ma_window": 10,
    "seed": 42,
    "cost_bps": 2.0,
    "cost_model": "real",
    "amv_liquidate": True,
    "amv_exit_timing": "close",
    "amv_fast_ma": 0,
    "amv_crash_same_day": False,
    "amv_exit_mode": "full",
    "amv_trim_ma": 10,
    "mv_min": 0.0,
    "mv_max": 1e9,
    "amv_path": DEFAULT_AMV_PATH,
    "calendar_path": DEFAULT_CALENDAR_PATH,
}

#: 命名版本。v4 = 最初的闸门；v5 = 额外叠加「两日累计 ≤ −3.4% 且 当日 ≤ −1.5%」的
#: 双条件出场（单日 −2.3% 与 MA10 两条都保留），在 100 个随机种子与三组 ETF 权重上
#: 稳定多出 0.1~0.2pp 年化、回撤浅 0.5~0.9pp。
PRESETS: Dict[str, Dict[str, Any]] = {
    "v4": {"two_day_exit": 0.0, "two_day_floor": 0.0},
    "v5": {"two_day_exit": 3.4, "two_day_floor": 1.5},
}


def preset_overrides(name: str) -> Dict[str, Any]:
    """返回某个命名版本的参数覆盖（供 CLI / API 用 ``--preset v5``）。"""
    try:
        return dict(PRESETS[name])
    except KeyError as exc:
        msg = f"未知版本 {name!r}（可用：{', '.join(sorted(PRESETS))}）"
        raise ValueError(msg) from exc


EXIT_LABELS = {
    "hold_3d": "3日不涨",
    "ma_break": "连续跌破黄线·清仓",
    "amv_exit": "0AMV 出清信号·全部清仓",
    "amv_fast": "0AMV 破快线·减半",
    "amv_half": "0AMV 跌破 MA10·减半",
    "white_trim": "连续跌破白线·减1/3",
    "big_drop": "放量大阴线",
    "shadow_bear": "巨量长影线(阴)·减到1/3",
    "shadow_bull_ma5": "巨量阳线·破5日线减1/3",
    "shadow_bull_white": "巨量阳线·破白线减1/3",
    "eod": "到期结算",
}


def _as_date_text(value: Any) -> str:
    if isinstance(value, (pd.Timestamp,)):
        return value.strftime("%Y%m%d")
    text = str(value)
    return text.replace("-", "")[:8] if "-" in text else text[:8]



def _apply_qfq(data: pd.DataFrame) -> pd.DataFrame:
    """前复权：OHLC × adj_factor / adj_factor[-1]，最后一根 bar 保持原始价。"""
    if "adj_factor" not in data.columns:
        return data
    adj = pd.to_numeric(data["adj_factor"], errors="coerce")
    if adj.isna().all():
        return data
    adj = adj.ffill().bfill()
    last = float(adj.iloc[-1])
    if not math.isfinite(last) or last <= 0:
        return data
    factor = (adj / last).to_numpy(dtype=float)
    out = data.copy()
    for col in ("open", "high", "low", "close"):
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").to_numpy(dtype=float) * factor
    return out


def prepare_bars(frame: pd.DataFrame, adjust: str = "qfq") -> Optional[Dict[str, Any]]:
    """把一只股票的日线整理成按日期查表的结构（黄线、5 日均量、涨跌幅）。

    ``adjust="qfq"`` 时先做前复权（默认），传入 ``"raw"`` 用不复权价。
    """
    if frame is None or len(frame) == 0:
        return None
    data = frame
    if "trade_date" not in data.columns:
        data = data.reset_index()
    if adjust == "qfq":
        data = _apply_qfq(data)
    if "trade_date" not in data.columns:
        return None
    dates = np.array([int(_as_date_text(v)) for v in data["trade_date"].tolist()], dtype=np.int64)
    close = pd.to_numeric(data["close"], errors="coerce").to_numpy(dtype=float)
    volume_col = "volume" if "volume" in data.columns else ("vol" if "vol" in data.columns else None)
    volume = (
        pd.to_numeric(data[volume_col], errors="coerce").to_numpy(dtype=float)
        if volume_col
        else np.full(len(close), np.nan)
    )
    series_close = pd.Series(close)
    ma5 = series_close.rolling(5, min_periods=5).mean()
    ma10 = series_close.rolling(10, min_periods=10).mean()
    ma20 = series_close.rolling(20, min_periods=20).mean()
    ma60 = series_close.rolling(60, min_periods=60).mean()
    bull = ((ma5 + ma10 + ma20 + ma60) / 4.0).to_numpy(dtype=float)
    vol_ma5 = pd.Series(volume).rolling(5, min_periods=5).mean().to_numpy(dtype=float)
    vol_ma20 = pd.Series(volume).rolling(20, min_periods=20).mean().to_numpy(dtype=float)
    pct = series_close.pct_change().to_numpy(dtype=float) * 100.0
    high = pd.to_numeric(data["high"], errors="coerce").to_numpy(dtype=float)
    low = pd.to_numeric(data["low"], errors="coerce").to_numpy(dtype=float)
    open_ = pd.to_numeric(data["open"], errors="coerce").to_numpy(dtype=float)
    # 白线＝知行短期趋势线：EMA(EMA(收盘,10),10)
    white = (
        series_close.ewm(span=10, adjust=False)
        .mean()
        .ewm(span=10, adjust=False)
        .mean()
        .to_numpy(dtype=float)
    )
    hi60 = pd.Series(high).rolling(60, min_periods=60).max().to_numpy(dtype=float)
    return {
        "dates": dates,
        "close": close,
        "open": open_,
        "high": high,
        "low": low,
        "volume": volume,
        "bull": bull,
        "ma5": ma5.to_numpy(dtype=float),
        "white": white,
        "vol_ma5": vol_ma5,
        "vol_ma20": vol_ma20,
        "hi60": hi60,
        "pct": pct,
    }


def _index_of(series: Mapping[str, Any], date_int: int) -> int:
    dates = series["dates"]
    position = int(np.searchsorted(dates, date_int))
    if position < len(dates) and int(dates[position]) == date_int:
        return position
    return -1


def _gate_signals(
    amv: pd.Series,
    *,
    entry_threshold: float,
    entry_floor: float,
    amv_stop: float,
    ma_window: int,
    two_day_exit: float = 0.0,
    two_day_floor: float = 0.0,
) -> Tuple[List[bool], List[bool]]:
    pct = amv.pct_change().to_numpy(dtype=float) * 100.0
    ma = amv.rolling(ma_window, min_periods=ma_window).mean().to_numpy(dtype=float)
    level = amv.to_numpy(dtype=float)
    entries: List[bool] = []
    exits: List[bool] = []
    for i in range(len(amv)):
        p = float(pct[i]) if not np.isnan(pct[i]) else 0.0
        prev = float(pct[i - 1]) if i > 0 and not np.isnan(pct[i - 1]) else 0.0
        single = p >= entry_threshold
        two_day = (p + prev) >= entry_threshold and p >= entry_floor
        entries.append(bool(single or two_day))
        broken = (not np.isnan(ma[i])) and float(level[i]) < float(ma[i])
        #: v5：两日累计跌幅够深、且今天还在跌（当日门槛比单日 −2.3% 更松才有增量）
        dive = bool(
            two_day_exit > 0
            and two_day_floor > 0
            and (p + prev) <= -two_day_exit
            and p <= -two_day_floor
        )
        exits.append(bool(broken or p <= amv_stop or dive))
    return entries, exits


def _shadow_mode(
    series: Mapping[str, Any],
    j: int,
    *,
    vol_mult: float,
    range_min: float,
    shadow_min: float,
    body_ratio: float,
    high_ratio: float,
) -> Optional[str]:
    """判断是不是「高位放巨量的长上下影线」。

    返回 ``"bull"``（收阳：收盘>开盘）、``"bear"``（收阴/假阴真阳）或 ``None``。
    """
    try:
        high = float(series["high"][j])
        low = float(series["low"][j])
        open_ = float(series["open"][j])
        close = float(series["close"][j])
        volume = float(series["volume"][j])
        vma = float(series["vol_ma20"][j])
        hi = float(series["hi60"][j])
    except (KeyError, IndexError, TypeError):
        return None
    if j <= 0:
        return None
    prev = float(series["close"][j - 1])
    if not all(math.isfinite(x) and x > 0 for x in (high, low, open_, close, prev, volume, vma, hi)):
        return None
    if volume < vol_mult * vma:
        return None
    if high < high_ratio * hi:
        return None
    span = (high - low) / prev * 100.0
    upper = (high - max(close, open_)) / prev * 100.0
    lower = (min(close, open_) - low) / prev * 100.0
    body = abs(close - open_) / prev * 100.0
    if span < range_min or upper < shadow_min or lower < shadow_min:
        return None
    if span > 0 and body / span > body_ratio:
        return None
    return "bull" if close > open_ else "bear"


@dataclass
class _Pos:
    code: str
    shares: float
    entry_price: float
    entry_date: str
    entry_index: int
    reached: bool = False
    below: int = 0
    last_close: float = 0.0
    stop_pending: bool = False
    shadow_mode: Optional[str] = None
    stage: int = 0
    below5: int = 0
    below_white: int = 0
    slot_shares: float = 0.0
    rearm: bool = False
    bucket: str = ""


_DATA_DIR = _Path(__file__).resolve().parents[2] / "data"


def load_st_intervals(data_dir: Union[str, Path, None] = None) -> Dict[str, List[Tuple[int, int]]]:
    """从 namechange 还原每只股票的 ST/*ST 区间（按证券简称含 ST 判定）。"""
    root = _Path(data_dir) if data_dir else _DATA_DIR
    path = root / "universe" / "namechange.parquet"
    result: Dict[str, List[Tuple[int, int]]] = {}
    if not path.exists():
        return result
    frame = pd.read_parquet(path)
    if frame.empty:
        return result
    mask = frame["name"].astype(str).str.contains("ST", na=False)
    for code, start, end in zip(
        frame.loc[mask, "ts_code"],
        frame.loc[mask, "start_date"],
        frame.loc[mask, "end_date"],
    ):
        start_date = 0 if start is None or pd.isna(start) else int(start)
        end_date = 99999999 if end is None or pd.isna(end) else int(end)
        result.setdefault(str(code), []).append((start_date, end_date))
    for spans in result.values():
        spans.sort()
    return result


def _is_st(
    code: str,
    date_int: int,
    intervals: Optional[Mapping[str, Sequence[Tuple[int, int]]]],
) -> bool:
    if not intervals:
        return False
    for start_date, end_date in intervals.get(code, ()):
        if start_date <= date_int <= end_date:
            return True
    return False



def _weekly_macd_above(amv: pd.Series, fast: int = 12, slow: int = 26) -> List[bool]:
    """0AMV 周线 MACD 快线（DIF）是否在水上。

    周线用 W-FRI 聚合；日线映射时只取「上一个已结束的周」，避免未来函数。
    """
    weekly = amv.resample("W-FRI").last().dropna()
    ema_fast = weekly.ewm(span=fast, adjust=False).mean()
    ema_slow = weekly.ewm(span=slow, adjust=False).mean()
    above = ((ema_fast - ema_slow) > 0).shift(1).fillna(False).to_numpy(dtype=bool)
    week_index = weekly.index
    out: List[bool] = []
    j = -1
    for ts in amv.index:
        while j + 1 < len(week_index) and week_index[j + 1] < ts:
            j += 1
        out.append(bool(above[j]) if j >= 0 else False)
    return out


_MV_LOOKUP_CACHE: Dict[str, Dict[int, float]] = {}


def _load_mv_lookup(data_dir: Any) -> Dict[str, Dict[int, float]]:
    """读 data/screen/circ_mv.parquet -> {code: {20240102: 流通市值(亿元)}}。"""
    global _MV_LOOKUP_CACHE
    if _MV_LOOKUP_CACHE:
        return _MV_LOOKUP_CACHE
    path = _Path(data_dir) / "screen" / "circ_mv.parquet"
    if not path.exists():
        return {}
    import pandas as pd

    frame = pd.read_parquet(path, columns=["ts_code", "trade_date", "circ_mv_yi"])
    frame["trade_date"] = frame["trade_date"].astype("int64")
    lookup: Dict[str, Dict[int, float]] = {}
    for code, date_int, mv in zip(frame["ts_code"], frame["trade_date"], frame["circ_mv_yi"]):
        lookup.setdefault(str(code), {})[int(date_int)] = float(mv)
    _MV_LOOKUP_CACHE = lookup
    return lookup


def run_b1_gate_backtest(
    bars: Mapping[str, Dict[str, Any]],
    amv: pd.Series,
    b1: Mapping[str, Sequence[Tuple[str, float]]],
    *,
    start: Optional[str] = None,
    end: Optional[str] = None,
    initial_cash: float = DEFAULT_INITIAL_CASH,
    max_positions: int = 3,
    hold_days: int = 999,
    min_gain: float = 3.0,
    stop_loss: float = 10.0,
    exclude_st: bool = True,
    st_intervals: Optional[Mapping[str, Sequence[Tuple[int, int]]]] = None,
    big_vol_mult: float = 2.0,
    big_drop: float = 0.0,
    white_trim: bool = True,
    readd_on_signal: bool = True,
    shadow_exit: bool = True,
    shadow_bear_trim: float = 0.6667,
    shadow_vol_mult: float = 2.0,
    shadow_range_min: float = 6.0,
    shadow_shadow_min: float = 2.0,
    shadow_body_ratio: float = 0.45,
    shadow_high_ratio: float = 0.97,
    entry_threshold: float = 4.0,
    entry_floor: float = 2.0,
    amv_stop: float = -2.3,
    two_day_exit: float = 0.0,
    two_day_floor: float = 0.0,
    ma_window: int = 10,
    seed: int = 42,
    cost_bps: float = 2.0,
    cost_model: str = "real",
    amv_liquidate: bool = True,
    amv_exit_timing: str = "close",
    amv_fast_ma: int = 0,
    amv_crash_same_day: bool = False,
    amv_exit_mode: str = "full",
    amv_trim_ma: int = 10,
    mv_min: float = 0.0,
    mv_max: float = 1e9,
    mv_lookup: Optional[Mapping[str, Mapping[int, float]]] = None,
    amv_weekly_macd: bool = False,
    amv_weekly_action: str = "gate",
    amv_weekly_confirm: bool = False,
    bucket_quota: Optional[Dict[str, int]] = None,
    bucket_edges: tuple = (100.0, 500.0),
    weekly_scope: str = "all",
) -> Dict[str, Any]:
    """跑一遍 B1 + 闸门策略，返回净值/成交/统计。"""
    if start:
        amv = amv.loc[amv.index >= pd.to_datetime(str(start), format="%Y%m%d")]
    if end:
        amv = amv.loc[amv.index <= pd.to_datetime(str(end), format="%Y%m%d")]
    if len(amv) < 30:
        msg = f"回测区间内的 0AMV 只有 {len(amv)} 个交易日，太短。"
        raise ValueError(msg)

    date_texts = [_as_date_text(t) for t in amv.index]
    date_ints = [int(text) for text in date_texts]
    entries, exits = _gate_signals(
        amv,
        entry_threshold=entry_threshold,
        entry_floor=entry_floor,
        amv_stop=amv_stop,
        ma_window=ma_window,
        two_day_exit=two_day_exit,
        two_day_floor=two_day_floor,
    )

    weekly_bull = _weekly_macd_above(amv) if amv_weekly_macd else None
    weekly_cut_done = False

    flat_cost = float(cost_bps) / 1e4
    if cost_model == "real":
        #: 佣金万 0.8（最低 5 元，本例单笔 5 万以上，最低佣金不binding）+ 过户费万 0.1
        def _buy_cost(_date: int) -> float:
            return 0.00008 + 0.00001

        def _sell_cost(date: int) -> float:
            #: 印花税：2023-08-28 起由千 1 降为万 5
            stamp = 0.0005 if date >= 20230828 else 0.001
            return 0.00008 + 0.00001 + stamp

    else:
        def _buy_cost(_date: int) -> float:
            return flat_cost

        def _sell_cost(_date: int) -> float:
            return flat_cost

    cash = float(initial_cash)
    positions: Dict[str, _Pos] = {}
    trades: List[Dict[str, Any]] = []
    values: List[float] = []
    held_fraction: List[float] = []
    traded_amount = 0.0
    readd_count = 0

    def _sell_fraction(
        pos: _Pos, fraction: float, price: float, why: str, date_text_value: str, index: int
    ) -> None:
        """按比例卖出一部分；不足一手或比例过大时一次卖完。"""
        nonlocal cash, traded_amount
        shares = float(pos.shares)
        frac = min(max(float(fraction), 0.0), 1.0)
        half = math.floor(shares * frac / 100.0) * 100.0
        if half < 100.0 or half >= shares:
            half = shares
        cash += half * price * (1.0 - _sell_cost(date_ints[index]))
        traded_amount += half * price
        trades.append(
            {
                "code": pos.code,
                "entry_date": pos.entry_date,
                "exit_date": date_text_value,
                "entry_price": pos.entry_price,
                "exit_price": price,
                "shares": half,
                "days": index - pos.entry_index,
                "exit_why": why,
                "ret": (price * (1.0 - _sell_cost(date_ints[index]))) / (pos.entry_price * (1.0 + _buy_cost(0))) - 1.0,
            }
        )
        pos.shares = shares - half
        if pos.shares <= 0:
            positions.pop(pos.code, None)

    def fill_last_close(code: str, date_int: int) -> None:
        pos = positions.get(code)
        if pos is None:
            return
        series = bars.get(code)
        if series is None:
            return
        j = _index_of(series, date_int)
        if j < 0:
            # 停牌/数据末端：退回最后一根可用的收盘价（只用历史，不引入未来数据）
            j = int(np.searchsorted(series["dates"], date_int, side="right")) - 1
            if j < 0:
                return
        price = float(series["close"][j])
        if not math.isnan(price) and price > 0:
            pos.last_close = price

    def mark_value(date_int: int) -> float:
        total = 0.0
        for code, pos in positions.items():
            fill_last_close(code, date_int)
            total += pos.shares * pos.last_close
        return cash + total

    gate = False
    liquidate_pending = False
    trim_pending = False
    _pct_arr = amv.pct_change().to_numpy(dtype=float) * 100.0
    _trim_ma_arr = amv.rolling(amv_trim_ma, min_periods=amv_trim_ma).mean().to_numpy(dtype=float)
    fast_trimmed = False
    amv_ma_fast = (amv.rolling(amv_fast_ma, min_periods=amv_fast_ma).mean()
                   .to_numpy(dtype=float) if amv_fast_ma else None)
    for i, date_text in enumerate(date_texts):
        date_int = date_ints[i]
        if exits[i]:
            gate = False
        elif entries[i]:
            gate = True

        # ---- 0AMV 周线 MACD 快线在水下：只许减仓 / 清仓 ----------------
        if weekly_bull is not None:
            above = weekly_bull[i]
            _scope = [c for c, p in positions.items()
                      if weekly_scope == "all" or p.bucket == weekly_scope]
            if not above and weekly_cut_done is False and _scope:
                if amv_weekly_action == "clear":
                    for code in _scope:
                        pos = positions[code]
                        series = bars.get(code)
                        if series is None:
                            continue
                        jj = _index_of(series, date_int)
                        if jj < 0:
                            continue
                        px_ = float(series["close"][jj])
                        if math.isnan(px_) or px_ <= 0:
                            continue
                        _sell_fraction(pos, 1.0, px_, "weekly_underwater", date_text, i)
                        positions.pop(code, None)
                    weekly_cut_done = True
                elif amv_weekly_action == "half":
                    for code in _scope:
                        pos = positions[code]
                        series = bars.get(code)
                        if series is None:
                            continue
                        jj = _index_of(series, date_int)
                        if jj < 0:
                            continue
                        px_ = float(series["close"][jj])
                        if math.isnan(px_) or px_ <= 0:
                            continue
                        _sell_fraction(pos, 0.5, px_, "weekly_underwater", date_text, i)
                    weekly_cut_done = True
            elif above:
                weekly_cut_done = False

        # ---- 0AMV 单日暴跌：当日收盘立即清仓 --------------------------
        if amv_crash_same_day and exits[i] and positions:
            for code in list(positions):
                pos = positions[code]
                series = bars.get(code)
                if series is None:
                    continue
                j = _index_of(series, date_int)
                if j < 0:
                    continue
                px_ = float(series["close"][j])
                if math.isnan(px_) or px_ <= 0:
                    continue
                cash += pos.shares * px_ * (1.0 - _sell_cost(date_int))
                traded_amount += pos.shares * px_
                trades.append({"code": code, "entry_date": pos.entry_date,
                               "exit_date": date_text, "entry_price": pos.entry_price,
                               "exit_price": px_, "shares": pos.shares,
                               "days": i - pos.entry_index, "exit_why": "amv_exit",
                               "ret": (px_ * (1.0 - _sell_cost(date_int)))
                               / (pos.entry_price * (1.0 + _buy_cost(0))) - 1.0})
                positions.pop(code, None)
            liquidate_pending = False

        # ---- 0AMV 破快线：全部持仓减半（各票只减一次） -----------------
        if amv_fast_ma and positions:
            fast_level = float(amv_ma_fast[i]) if not math.isnan(amv_ma_fast[i]) else None
            if fast_level is not None and float(amv.iloc[i]) >= fast_level:
                fast_trimmed = False
            elif (fast_level is not None and float(amv.iloc[i]) < fast_level
                  and not fast_trimmed):
                fast_trimmed = True
                for code in list(positions):
                    pos = positions[code]
                    series = bars.get(code)
                    if series is None:
                        continue
                    j = _index_of(series, date_int)
                    if j < 0:
                        continue
                    px_ = float(series["close"][j])
                    if math.isnan(px_) or px_ <= 0:
                        continue
                    lots = math.floor(pos.shares * 0.5 / 100.0) * 100.0
                    if lots < 100.0 or lots >= pos.shares:
                        continue
                    cash += lots * px_ * (1.0 - _sell_cost(date_int))
                    traded_amount += lots * px_
                    trades.append({"code": code, "entry_date": pos.entry_date,
                                   "exit_date": date_text, "entry_price": pos.entry_price,
                                   "exit_price": px_, "shares": lots,
                                   "days": i - pos.entry_index, "exit_why": "amv_fast",
                                   "ret": (px_ * (1.0 - _sell_cost(date_int)))
                                   / (pos.entry_price * (1.0 + _buy_cost(0))) - 1.0})
                    pos.shares -= lots

        # ---- 0AMV 跌破 MA10：昨日信号 → 今日收盘减半 -------------------
        if amv_exit_mode == "trim" and trim_pending and positions:
            trim_pending = False
            for code in list(positions):
                pos = positions[code]
                series = bars.get(code)
                if series is None:
                    continue
                j = _index_of(series, date_int)
                if j < 0:
                    continue
                px_ = float(series["close"][j])
                if math.isnan(px_) or px_ <= 0:
                    continue
                lots = math.floor(pos.shares * 0.5 / 100.0) * 100.0
                if lots < 100.0 or lots >= pos.shares:
                    continue
                cash += lots * px_ * (1.0 - _sell_cost(date_int))
                traded_amount += lots * px_
                trades.append({"code": code, "entry_date": pos.entry_date,
                               "exit_date": date_text, "entry_price": pos.entry_price,
                               "exit_price": px_, "shares": lots,
                               "days": i - pos.entry_index, "exit_why": "amv_half",
                               "ret": (px_ * (1.0 - _sell_cost(date_int)))
                               / (pos.entry_price * (1.0 + _buy_cost(0))) - 1.0})
                pos.shares -= lots

        # ---- 0AMV 出清：昨日出现离场信号 → 今日开盘/收盘全部清仓 ------
        if amv_liquidate and liquidate_pending and positions:
            for code in list(positions):
                pos = positions[code]
                series = bars.get(code)
                if series is None:
                    continue
                j = _index_of(series, date_int)
                if j < 0:
                    continue
                price = float(series["open" if amv_exit_timing == "open" else "close"][j])
                if math.isnan(price) or price <= 0:
                    continue
                proceeds = pos.shares * price * (1.0 - _sell_cost(date_int))
                cash += proceeds
                traded_amount += pos.shares * price
                trades.append(
                    {
                        "code": code,
                        "entry_date": pos.entry_date,
                        "exit_date": date_text,
                        "entry_price": pos.entry_price,
                        "exit_price": price,
                        "shares": pos.shares,
                        "days": i - pos.entry_index,
                        "exit_why": "amv_exit",
                        "ret": (price * (1.0 - _sell_cost(date_int)))
                        / (pos.entry_price * (1.0 + _buy_cost(0))) - 1.0,
                    }
                )
                positions.pop(code, None)
        if amv_exit_mode == "trim" and exits[i]:
            _p = float(_pct_arr[i]) if not math.isnan(_pct_arr[i]) else 0.0
            _lv = float(amv.iloc[i])
            _ma = float(_trim_ma_arr[i]) if not math.isnan(_trim_ma_arr[i]) else None
            if _p <= amv_stop:
                liquidate_pending = True
            elif _ma is not None and _lv < _ma:
                trim_pending = True
        else:
            liquidate_pending = bool(exits[i])
            if amv_weekly_confirm:
                #: 双条件确认：日线走弱时还要看周线 DIF 是否也在水下，否则只停新仓不清仓
                liquidate_pending = bool(
                    liquidate_pending and weekly_bull is not None and not weekly_bull[i]
                )

        # ---- 个股离场（收盘价） -------------------------------------
        for code in list(positions):
            pos = positions[code]
            series = bars.get(code)
            if series is None:
                continue
            j = _index_of(series, date_int)
            if j < 0:
                continue
            price = float(series["close"][j])
            if math.isnan(price) or price <= 0:
                continue
            pos.last_close = price
            bull = float(series["bull"][j])
            cum_pct = (price / pos.entry_price - 1.0) * 100.0 if pos.entry_price > 0 else 0.0
            if not pos.reached and cum_pct >= min_gain:
                pos.reached = True
            why: Optional[str] = None
            if stop_loss > 0:
                if cum_pct <= -abs(stop_loss):
                    if pos.stop_pending:
                        why = "stop_loss"  # 昨天已跌破、今天仍在线下：确认止损
                    else:
                        pos.stop_pending = True  # 首次跌破：先登记，等次日确认
                elif pos.stop_pending:
                    pos.stop_pending = False  # 次日收回止损线之上：反包，解除
            vol_ma5 = float(series["vol_ma5"][j])
            if (
                why is None
                and big_drop < 0
                and vol_ma5 > 0
                and float(series["volume"][j]) >= big_vol_mult * vol_ma5
                and float(series["pct"][j]) <= big_drop
            ):
                why = "big_drop"

            # ---- 高位放巨量的长上下影线 ----------------------------------
            # 阴线：当天直接减到 1/3，剩下的 1/3 交给「连续两天跌破黄线」；
            # 阳线：三档止盈——破 5 日线减 1/3 → 破白线减 1/3 → 破黄线清掉最后 1/3。
            if why is None and shadow_exit and pos.shadow_mode is None:
                mode = _shadow_mode(
                    series,
                    j,
                    vol_mult=shadow_vol_mult,
                    range_min=shadow_range_min,
                    shadow_min=shadow_shadow_min,
                    body_ratio=shadow_body_ratio,
                    high_ratio=shadow_high_ratio,
                )
                if mode is not None:
                    pos.shadow_mode = mode
                    if mode == "bear":
                        _sell_fraction(pos, shadow_bear_trim, price, "shadow_bear", date_text, i)
                        pos.stage = 2
                        if pos.shares <= 0:
                            continue

            # ---- 三条线都要求「连续两天收盘有效跌破」 ----------------------
            ma5 = float(series["ma5"][j]) if "ma5" in series else float("nan")
            white = float(series["white"][j]) if "white" in series else float("nan")
            pos.below5 = pos.below5 + 1 if (not math.isnan(ma5) and price < ma5) else 0
            pos.below_white = pos.below_white + 1 if (not math.isnan(white) and price < white) else 0
            pos.below = pos.below + 1 if (not math.isnan(bull) and price < bull) else 0

            if why is None and pos.shadow_mode == "bull":
                if pos.stage == 0 and pos.below5 >= 2:
                    _sell_fraction(pos, 1.0 / 3.0, price, "shadow_bull_ma5", date_text, i)
                    pos.stage = 1
                    if pos.shares <= 0:
                        continue
            # ---- 白线：有效跌破减 1/3（之后若再出新 B1 可补回） ----------
            if why is None and white_trim and pos.below_white >= 2 and pos.shares > 0:
                slot = pos.slot_shares if pos.slot_shares > 0 else pos.shares
                trim = math.floor(slot / 3.0 / 100.0) * 100.0
                if trim < 100.0 or trim >= pos.shares:
                    trim = pos.shares
                _sell_fraction(pos, trim / pos.shares, price, "white_trim", date_text, i)
                pos.below_white = 0
                pos.rearm = True
                if pos.shares <= 0:
                    continue

            # ---- 黄线：有效跌破清掉全部 ----------------------------------
            if why is None and pos.below >= 2:
                why = "ma_break"
            if why is None and (not pos.reached) and (i - pos.entry_index) >= hold_days and cum_pct < min_gain:
                why = "hold_3d"
            if why is None:
                continue
            proceeds = pos.shares * price * (1.0 - _sell_cost(date_int))
            cash += proceeds
            traded_amount += pos.shares * price
            trades.append(
                {
                    "code": code,
                    "entry_date": pos.entry_date,
                    "exit_date": date_text,
                    "entry_price": pos.entry_price,
                    "exit_price": price,
                    "shares": pos.shares,
                    "days": i - pos.entry_index,
                    "exit_why": why,
                    "ret": (price * (1.0 - _sell_cost(date_int))) / (pos.entry_price * (1.0 + _buy_cost(0))) - 1.0,
                }
            )
            positions.pop(code, None)

        # ---- 白线减仓后补回：本票又出现在 B1 名单里就买回原仓位 --------
        if readd_on_signal and positions and (weekly_bull is None or weekly_bull[i]):
            today_codes = {code for code, _score in b1.get(date_text, ())}
            for code in list(positions):
                pos = positions[code]
                if not pos.rearm or code not in today_codes:
                    continue
                series = bars.get(code)
                if series is None:
                    continue
                j = _index_of(series, date_int)
                if j < 0:
                    continue
                price = float(series["close"][j])
                if math.isnan(price) or price <= 0:
                    continue
                target = pos.slot_shares if pos.slot_shares > 0 else pos.shares
                need = target - pos.shares
                lots = math.floor(min(need, cash / (price * (1.0 + _buy_cost(date_int)))) / 100.0) * 100.0
                if lots < 100.0:
                    continue
                amount = lots * price * (1.0 + _buy_cost(date_int))
                if amount > cash:
                    continue
                cash -= amount
                traded_amount += lots * price
                total = pos.shares + lots
                pos.entry_price = (pos.entry_price * pos.shares + price * lots) / total
                pos.shares = total
                pos.rearm = False
                readd_count += 1

        # ---- 开仓（收盘价） ------------------------------------------
        free = max_positions - len(positions)
        weekly_ok = weekly_bull is None or weekly_bull[i]
        if gate and free > 0 and weekly_ok:
            equity = mark_value(date_int)
            slot_value = equity / max_positions
            candidates: List[str] = []
            for code, _score in b1.get(date_text, ()):
                if code in positions:
                    continue
                series = bars.get(code)
                if series is None:
                    continue
                j = _index_of(series, date_int)
                if j < 0:
                    continue
                price = float(series["close"][j])
                if math.isnan(price) or price <= 0:
                    continue
                if float(series["volume"][j]) <= 0:
                    continue
                pct = float(series["pct"][j])
                if not math.isnan(pct) and pct >= 9.8:
                    continue  # 涨停买不进
                if exclude_st and _is_st(code, date_int, st_intervals):
                    continue  # 当天是 ST/*ST
                tag = ""
                if mv_lookup is not None:
                    mv = mv_lookup.get(code, {}).get(date_int)
                    if mv is None or mv < mv_min or mv > mv_max:
                        continue  # 流通市值不在区间内（取不到也跳过）
                    if bucket_quota is not None:
                        if mv < bucket_edges[0]:
                            tag = "small"
                        elif mv < bucket_edges[1]:
                            tag = "mid"
                        else:
                            tag = "large"
                        used = sum(1 for p in positions.values() if p.bucket == tag)
                        if used >= bucket_quota.get(tag, 0):
                            continue  # 该桶已满
                candidates.append((code, tag))
            if candidates:
                rng = random.Random(f"{seed}:{date_text}")
                picks = rng.sample(candidates, k=min(free, len(candidates)))
                for code, tag in picks:
                    if bucket_quota is not None:
                        used = sum(1 for p in positions.values() if p.bucket == tag)
                        if used >= bucket_quota.get(tag, 0):
                            continue
                    if code in positions:
                        continue
                    series = bars[code]
                    j = _index_of(series, date_int)
                    price = float(series["close"][j])
                    budget = min(cash, slot_value)
                    shares = math.floor(budget * (1.0 - _buy_cost(date_int)) / price / 100.0) * 100.0
                    if shares < 100:
                        continue
                    amount = shares * price * (1.0 + _buy_cost(date_int))
                    if amount > cash:
                        shares -= 100.0
                        if shares < 100:
                            continue
                        amount = shares * price * (1.0 + _buy_cost(date_int))
                    cash -= amount
                    traded_amount += shares * price
                    positions[code] = _Pos(
                        code=code,
                        shares=shares,
                        entry_price=price,
                        entry_date=date_text,
                        entry_index=i,
                        last_close=price,
                        slot_shares=shares,
                        bucket=tag,
                    )

        values.append(mark_value(date_int))
        held_fraction.append(len(positions) / max_positions)

    last_date = date_texts[-1]
    last_int = date_ints[-1]
    for code, pos in list(positions.items()):
        fill_last_close(code, last_int)
        # 期末记账性平仓：把卖出回款计入现金，否则最后一天的净值会掉成「只剩现金」
        cash += pos.shares * pos.last_close * (1.0 - _sell_cost(last_int))
        traded_amount += pos.shares * pos.last_close
        trades.append(
            {
                "code": code,
                "entry_date": pos.entry_date,
                "exit_date": last_date,
                "entry_price": pos.entry_price,
                "exit_price": pos.last_close,
                "shares": pos.shares,
                "days": len(date_texts) - 1 - pos.entry_index,
                "exit_why": "eod",
                "ret": (pos.last_close * (1.0 - _sell_cost(date_ints[-1]))) / (pos.entry_price * (1.0 + _buy_cost(0))) - 1.0,
            }
        )
    positions.clear()
    values[-1] = mark_value(last_int)

    frame = pd.DataFrame(trades)
    round_trips = frame["ret"].tolist() if len(frame) else []
    metrics = compute_metrics(
        MetricsInput(
            values=values,
            round_trip_returns=round_trips,
            exposure=float(np.mean(held_fraction)) if held_fraction else 0.0,
            turnover=(traded_amount / max(initial_cash, 1e-9)),
        )
    )
    breakdown: Dict[str, int] = {}
    if len(frame):
        for why, count in frame["exit_why"].value_counts().items():
            breakdown[str(why)] = int(count)
    return {
        "dates": date_texts,
        "values": values,
        "held_fraction": held_fraction,
        "trades": frame,
        "metrics": metrics,
        "exit_breakdown": breakdown,
        "gate_days": int(sum(1 for flag in entries if flag)),
        "exit_signal_days": int(sum(1 for flag in exits if flag)),
        "distinct_codes": int(frame["code"].nunique()) if len(frame) else 0,
        "readd_count": int(readd_count),
        "weekly_macd_days": (int(sum(1 for flag in weekly_bull if flag))
                             if weekly_bull is not None else None),
    }


@dataclass(frozen=True)
class B1GateStrategy(BaseStrategy):
    """B1 选股 + 0AMV 闸门，满仓 3 只、各 1/3。"""

    name: str = "b1-gate"
    max_positions: int = 3
    hold_days: int = 999
    min_gain: float = 3.0
    stop_loss: float = 10.0
    exclude_st: bool = True
    big_vol_mult: float = 2.0
    big_drop: float = 0.0
    white_trim: bool = True
    readd_on_signal: bool = True
    shadow_exit: bool = True
    shadow_bear_trim: float = 0.6667
    shadow_vol_mult: float = 2.0
    shadow_range_min: float = 6.0
    shadow_shadow_min: float = 2.0
    shadow_body_ratio: float = 0.45
    shadow_high_ratio: float = 0.97
    entry_threshold: float = 4.0
    entry_floor: float = 2.0
    amv_stop: float = -2.3
    two_day_exit: float = 0.0
    two_day_floor: float = 0.0
    mv_min: float = 0.0
    mv_max: float = 1e9
    ma_window: int = 10
    seed: int = 42
    cost_bps: float = 2.0
    cost_model: str = "real"
    initial_cash: float = DEFAULT_INITIAL_CASH
    amv_path: str = DEFAULT_AMV_PATH
    calendar_path: str = DEFAULT_CALENDAR_PATH
    amv_liquidate: bool = True
    amv_exit_timing: str = "close"
    amv_fast_ma: int = 0
    amv_crash_same_day: bool = False
    amv_exit_mode: str = "full"
    amv_trim_ma: int = 10

    @classmethod
    def parameter_defaults(cls) -> Dict[str, Any]:
        return dict(PARAMETER_DEFAULTS)

    def parameters(self) -> Dict[str, Any]:
        return {field.name: getattr(self, field.name) for field in fields(self)}

    def run(self, context: StrategyContext) -> StrategyResult:
        scope = context.scope
        settings = get_settings()
        data_dir = settings.paths.data_dir
        b1 = load_b1_panel(data_dir)
        if not b1:
            msg = (
                "还没有 B1 名单：请先在服务器上跑 `python scripts/ingestion/build_b1_panel.py`，"
                "生成 data/screen/b1_daily.parquet 之后再回测。"
            )
            raise ValueError(msg)

        start = getattr(scope, "start_date", None)
        end = getattr(scope, "end_date", None)
        start_text = _as_date_text(start) if start else None
        end_text = _as_date_text(end) if end else None

        bars: Dict[str, Dict[str, Any]] = {}
        for key, frame in (context.market_data or {}).items():
            text = str(key)
            # 行情服务给的 key 形如 ``stock:600000.SZ``；统一取裸代码，才能和 B1 名单对上
            bare = text.split(":", 1)[1] if ":" in text else text
            prepared = prepare_bars(frame)
            if prepared is not None:
                bars[bare] = prepared

        amv = load_amv_series(self.amv_path, self.calendar_path)
        mv_lookup = None
        if self.mv_min > 0 or self.mv_max < 1e9:
            mv_lookup = _load_mv_lookup(data_dir)
            if not mv_lookup:
                msg = (
                    "还没有流通市值表：请先跑 `python scripts/ingestion/build_mv_map.py`，"
                    "生成 data/screen/circ_mv.parquet 之后再用 mv_min/mv_max。"
                )
                raise ValueError(msg)
        result = run_b1_gate_backtest(
            bars,
            amv,
            b1,
            start=start_text,
            end=end_text,
            initial_cash=self.initial_cash,
            max_positions=self.max_positions,
            hold_days=self.hold_days,
            min_gain=self.min_gain,
            stop_loss=self.stop_loss,
            exclude_st=self.exclude_st,
            st_intervals=load_st_intervals() if self.exclude_st else None,
            big_vol_mult=self.big_vol_mult,
            big_drop=self.big_drop,
            white_trim=self.white_trim,
            readd_on_signal=self.readd_on_signal,
            shadow_exit=self.shadow_exit,
            shadow_bear_trim=self.shadow_bear_trim,
            shadow_vol_mult=self.shadow_vol_mult,
            shadow_range_min=self.shadow_range_min,
            shadow_shadow_min=self.shadow_shadow_min,
            shadow_body_ratio=self.shadow_body_ratio,
            shadow_high_ratio=self.shadow_high_ratio,
            entry_threshold=self.entry_threshold,
            entry_floor=self.entry_floor,
            amv_stop=self.amv_stop,
            two_day_exit=self.two_day_exit,
            two_day_floor=self.two_day_floor,
            amv_liquidate=self.amv_liquidate,
            amv_exit_timing=self.amv_exit_timing,
            amv_fast_ma=self.amv_fast_ma,
            amv_crash_same_day=self.amv_crash_same_day,
            amv_exit_mode=self.amv_exit_mode,
            amv_trim_ma=self.amv_trim_ma,
            mv_min=self.mv_min,
            mv_max=self.mv_max,
            mv_lookup=mv_lookup,
            ma_window=self.ma_window,
            seed=self.seed,
            cost_bps=self.cost_bps,
            cost_model=self.cost_model,
        )

        dates = result["dates"]
        values = result["values"]
        drawdowns = drawdown_series(values)
        equity_curve = [
            EquityPoint(
                trade_date=date,
                value=float(value),
                return_rate=float(value) / float(self.initial_cash) - 1.0,
                drawdown=float(dd),
            )
            for date, value, dd in zip(dates, values, drawdowns)
        ]

        cost = float(self.cost_bps) / 1e4  # 仅用于成交记录的 fee 展示
        records: List[TradeRecord] = []
        for row in result["trades"].itertuples():
            asset = AssetRef(asset_type=AssetType.STOCK, code=str(row.code))
            buy_amount = float(row.shares) * float(row.entry_price)
            sell_amount = float(row.shares) * float(row.exit_price)
            records.append(
                TradeRecord(
                    trade_date=str(row.entry_date),
                    asset=asset,
                    side="buy",
                    price=float(row.entry_price),
                    quantity=float(row.shares),
                    amount=buy_amount,
                    fee=buy_amount * cost,
                    reason="b1",
                    cash_after=0.0,
                    position_after=float(row.shares),
                )
            )
            records.append(
                TradeRecord(
                    trade_date=str(row.exit_date),
                    asset=asset,
                    side="sell",
                    price=float(row.exit_price),
                    quantity=float(row.shares),
                    amount=sell_amount,
                    fee=sell_amount * cost,
                    reason=str(row.exit_why),
                    cash_after=sell_amount,
                    position_after=0.0,
                    pnl=sell_amount * (1.0 - cost) - buy_amount * (1.0 + cost),
                )
            )

        payload = {
            "parameters": self.parameters(),
            "rule": "0AMV 开闸 → 每日 B1 名单随机 3 只各 1/3；三条个股离场",
            "first_trade_date": dates[0],
            "last_trade_date": dates[-1],
            "trade_count": int(len(result["trades"])),
            "distinct_codes": result["distinct_codes"],
            "exit_breakdown": result["exit_breakdown"],
            "gate_open_days": result["gate_days"],
            "gate_close_days": result["exit_signal_days"],
            "avg_positions": float(np.mean([f * self.max_positions for f in result["held_fraction"]]))
            if result["held_fraction"]
            else 0.0,
        }
        return StrategyResult(
            strategy_name=self.name,
            scope=scope,
            payload=payload,
            equity_curve=equity_curve,
            trades=records,
            metrics=PerformanceMetrics(**result["metrics"]),
        )


def configure_strategy(strategy: Any, params: Mapping[str, Any] | None) -> Any:
    """按 ``params`` 覆盖默认值（未知键直接报错，避免静默忽略）。"""
    if not params:
        return strategy
    from dataclasses import replace

    allowed = {field.name for field in fields(strategy)}
    unknown = sorted(set(params) - allowed)
    if unknown:
        msg = f"策略 {getattr(strategy, 'name', '')} 不认识参数：{', '.join(unknown)}"
        raise ValueError(msg)
    clean: Dict[str, Any] = {}
    for key, value in params.items():
        if key in {"exclude_st", "shadow_exit", "amv_liquidate", "amv_crash_same_day"}:
            clean[key] = bool(value)
        elif key in {"max_positions", "hold_days", "ma_window", "seed", "amv_fast_ma", "amv_trim_ma"}:
            clean[key] = int(value)
        elif key in {
            "min_gain",
            "stop_loss",
            "big_vol_mult",
            "big_drop",
            "shadow_bear_trim",
            "shadow_vol_mult",
            "shadow_range_min",
            "shadow_shadow_min",
            "shadow_body_ratio",
            "shadow_high_ratio",
            "entry_threshold",
            "entry_floor",
            "amv_stop",
            "two_day_exit",
            "two_day_floor",
            "mv_min",
            "mv_max",
            "cost_bps",
            "initial_cash",
        }:
            clean[key] = float(value)
        elif key in {"amv_path", "calendar_path", "amv_exit_timing", "amv_exit_mode"}:
            clean[key] = str(value)
    return replace(strategy, **clean)
