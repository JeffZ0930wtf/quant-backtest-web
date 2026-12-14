"""0AMV strategy — a line-by-line port of the validated reference engine.

Reference (read-only, upper project): ``amv_bt/backtest2.py::run`` with the
golden configuration from ``amv_bt/final_spec.py``::

    e1=4.0, ent_extra=((pct+pct.shift(1) >= 4.0) & (pct >= 2.0)),
    ma=10, use_ma=True, intraday=4.0, intraday_ref='pos_peak',
    same_day=True, x_same_day=True, x_amv=-2.3, cost_bps=2.0

State machine (all-in, long only, fractional shares):

* orders derived from the close of day ``t`` fill at the open of ``t+1``;
* the entry signal may also fill at the close of the signal day ("14:50 rule");
* exits, in priority order:
  1. intraday stop: price falls ``peak_stop`` below the highest price since
     entry — fill ``max(peak*(1-peak_stop), open)``;
  2. 0AMV close below its ``ma_window`` MA — sell at the next open;
  3. 0AMV day pct <= ``amv_stop`` — sell at the same close (14:50);
  4. 0AMV two-day dive (``two_day_exit`` > 0): pct(t) + pct(t-1) <= -two_day_exit
     and pct(t) <= -two_day_floor — sell at the same close;
  5. after a stop-out no re-entry on the same trading day.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

from app.backtest.provenance import frame_sha256, stable_file_evidence
from app.backtest.metrics import MetricsInput, compute_metrics, drawdown_series
from app.core.paths import amv_bt_root
from app.market.scope import AssetRef, AssetType, MarketScope
from app.strategy.base import (
    BaseStrategy,
    EquityPoint,
    PerformanceMetrics,
    StrategyContext,
    StrategyResult,
    TradeRecord,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = PROJECT_ROOT.parent
AMV_DATA_DIR = amv_bt_root() / "data"

DEFAULT_AMV_PATH = str(AMV_DATA_DIR / "amv_partial.npy")
DEFAULT_CALENDAR_PATH = str(AMV_DATA_DIR / "calendar.json")
DEFAULT_PRICE_CODE = "etf512100_qfq"
DEFAULT_INITIAL_CASH = 1_000_000.0

#: Default parameters exposed to the HTTP layer (must stay JSON serializable).
PARAMETER_DEFAULTS: dict[str, Any] = {
    "price_code": DEFAULT_PRICE_CODE,
    "price_source": "auto",
    "entry_threshold": 4.0,
    "entry_floor": 2.0,
    "peak_stop": 0.04,
    "ma_window": 10,
    "amv_stop": -2.3,
    "two_day_exit": 0.0,
    "two_day_floor": 0.0,
    "cost_bps": 2.0,
    "initial_cash": DEFAULT_INITIAL_CASH,
    "amv_path": DEFAULT_AMV_PATH,
    "calendar_path": DEFAULT_CALENDAR_PATH,
}

_TRADE_COLUMNS = [
    "entry_date",
    "entry_px",
    "entry_why",
    "cash0",
    "str",
    "stop",
    "exit_date",
    "exit_px",
    "exit_why",
    "ret",
]

_REASON_BY_EXIT = {
    "intraday": "peak_stop",
    "amv1450": "amv_stop",
    "amv2d": "amv_two_day",
    "ma": "ma_break",
    "eod": "eod",
    # amv-scale（分批减仓）沿用 amv_stop 作为契约原因码，细分见 payload
    "scale": "amv_stop",
    "amv_ma": "amv_stop",
}


# --------------------------------------------------------------------------- #
# data loading
# --------------------------------------------------------------------------- #
def resolve_amv_path(amv_path: str | Path | None = None) -> Path:
    path = Path(amv_path or DEFAULT_AMV_PATH)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    if not path.exists():
        msg = f"0AMV 序列文件不存在：{path}"
        raise FileNotFoundError(msg)
    return path


def resolve_calendar_path(calendar_path: str | Path | None = None) -> Path:
    path = Path(calendar_path or DEFAULT_CALENDAR_PATH)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    if not path.exists():
        msg = f"0AMV 交易日历文件不存在：{path}"
        raise FileNotFoundError(msg)
    return path


def resolve_price_path(price_code: str = DEFAULT_PRICE_CODE, data_dir: str | Path | None = None) -> Path:
    """Locate ``<price_code>.csv`` under ``amv_bt/data`` (accepts bare codes too)."""
    base = Path(data_dir) if data_dir is not None else AMV_DATA_DIR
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
    msg = f"价格文件不存在：{candidates[0]}"
    raise FileNotFoundError(msg)


def load_amv_series(amv_path: str | Path | None = None, calendar_path: str | Path | None = None) -> pd.Series:
    """Load the 0AMV level series, dropping non-positive padding values."""
    values_path = resolve_amv_path(amv_path)
    calendar_file = resolve_calendar_path(calendar_path)
    values_before = _capture_file_evidence(values_path, role="amv_values")
    values = np.asarray(np.load(values_path), dtype=float)
    values_after = _capture_file_evidence(values_path, role="amv_values")
    calendar_before = _capture_file_evidence(calendar_file, role="amv_calendar")
    calendar_text = calendar_file.read_text(encoding="utf-8")
    calendar_after = _capture_file_evidence(calendar_file, role="amv_calendar")
    dates = json.loads(calendar_text)
    if len(values) != len(dates):
        msg = f"0AMV 数值 {len(values)} 个，但日历 {len(dates)} 个，长度不一致。"
        raise ValueError(msg)
    series = pd.Series(values, index=pd.to_datetime(dates), dtype=float).sort_index()
    series = series[series > 0]
    series.attrs["_qbw_input_evidence"] = [
        _finish_file_evidence(values_before, values_after),
        _finish_file_evidence(calendar_before, calendar_after),
    ]
    return series


def load_price_frame(
    price_code: str = DEFAULT_PRICE_CODE, data_dir: str | Path | None = None
) -> pd.DataFrame:
    """Load an OHLC frame indexed by ``DatetimeIndex`` (same columns as the reference)."""
    path = resolve_price_path(price_code, data_dir=data_dir)
    before = _capture_file_evidence(path, role="reference_price")
    frame = pd.read_csv(path, parse_dates=["date"])
    after = _capture_file_evidence(path, role="reference_price")
    for column in ("open", "high", "low", "close", "volume", "amount", "pct"):
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    result = frame.set_index("date").sort_index()
    result.attrs["_qbw_input_evidence"] = [_finish_file_evidence(before, after)]
    return result


def _capture_file_evidence(path: str | Path, *, role: str) -> dict[str, Any]:
    try:
        return stable_file_evidence(path, role=role)
    except Exception:
        return {
            "path": str(path),
            "role": role,
            "sha256": None,
            "size": None,
            "mtime_ns": None,
            "stable": False,
        }


def _finish_file_evidence(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    stable = (
        before.get("stable") is True
        and after.get("stable") is True
        and before.get("sha256") == after.get("sha256")
        and before.get("size") == after.get("size")
        and before.get("mtime_ns") == after.get("mtime_ns")
    )
    return {**before, "stable": stable, "sha256": before.get("sha256") if stable else None}


# --------------------------------------------------------------------------- #
# reference engine port
# --------------------------------------------------------------------------- #
def run_amv_backtest(
    px: pd.DataFrame,
    amv: pd.Series,
    *,
    entry_threshold: float = 4.0,
    entry_floor: float = 2.0,
    peak_stop: float = 0.04,
    ma_window: int = 10,
    amv_stop: float = -2.3,
    two_day_exit: float = 0.0,
    two_day_floor: float = 0.0,
    cost_bps: float = 2.0,
) -> tuple[pd.Series, pd.Series, pd.DataFrame]:
    """Run the 0AMV state machine; returns ``(nav, held, trades)``.

    ``nav`` is a unit NAV (starts at 1.0) so results do not depend on capital.
    ``trades`` has one row per round trip with the reference column layout.
    """
    df = px.sort_index()
    idx = df.index
    o = df["open"].to_numpy(dtype=float)
    h = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    c = df["close"].to_numpy(dtype=float)
    n = len(idx)
    if n == 0:
        msg = "价格序列为空，无法回测。"
        raise ValueError(msg)

    pct = amv.pct_change() * 100.0
    two = pct + pct.shift(1)
    ma_series = amv.rolling(ma_window).mean()

    p = pct.reindex(idx).to_numpy(dtype=float)
    p_two = two.reindex(idx).to_numpy(dtype=float)
    ma_v = ma_series.reindex(idx).to_numpy(dtype=float)
    amv_v = amv.reindex(idx).to_numpy(dtype=float)

    # v5: two-day dive exit (both thresholds must be > 0 to switch it on)
    dive_on = float(two_day_exit) > 0 and float(two_day_floor) > 0
    dive_arr = (
        (np.nan_to_num(p_two, nan=0.0) <= -float(two_day_exit))
        & (np.nan_to_num(p, nan=0.0) <= -float(two_day_floor))
        if dive_on
        else np.zeros(n, dtype=bool)
    )

    ent1 = np.nan_to_num(p, nan=-99.0) >= entry_threshold
    # two-day cumulative rule: pct(t) + pct(t-1) >= threshold AND pct(t) >= floor
    ent_two = (np.nan_to_num(p_two, nan=-99.0) >= entry_threshold) & (
        np.nan_to_num(p, nan=-99.0) >= entry_floor
    )
    ent_ex = ent_two & ~ent1

    cost = float(cost_bps) / 1e4
    cash, shares, pos = 1.0, 0.0, 0
    nav = np.empty(n)
    held = np.zeros(n, dtype=bool)
    trades: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    pending: str | None = None
    pending_reason: str | None = None
    pending_strength = 0.0
    peak = 0.0

    def sig(t: int) -> tuple[bool, float]:
        if ent1[t]:
            return True, float(p[t])
        if ent_ex[t]:
            return True, float(p_two[t])
        return False, 0.0

    def open_position(t: int, px_: float, why: str, strength: float, cash0: float) -> None:
        nonlocal cash, shares, pos, cur, peak
        shares = cash0 / px_
        cash = 0.0
        pos = 1
        peak = px_ / (1.0 + cost)
        cur = {
            "entry_date": idx[t],
            "entry_px": px_,
            "entry_why": why,
            "cash0": cash0,
            "str": strength,
            "stop": float(peak_stop) if peak_stop else 0.0,
        }

    def close_trade(t: int, px_: float, why: str) -> None:
        nonlocal cash, shares, pos, cur, peak
        cash = shares * px_
        shares = 0.0
        pos = 0
        assert cur is not None
        cur.update(exit_date=idx[t], exit_px=px_, exit_why=why)
        cur["ret"] = cash / cur["cash0"] - 1.0
        trades.append(cur)
        cur = None
        peak = 0.0

    for t in range(n):
        exited_today = False
        # --- 1. fills from yesterday's close decision ---
        if pending is not None:
            if pending == "buy" and pos == 0:
                open_position(t, o[t] * (1.0 + cost), pending_reason or "next-open", pending_strength, cash)
            elif pending == "sell" and pos == 1:
                close_trade(t, o[t] * (1.0 - cost), pending_reason or "ma")
                exited_today = True
            pending = None
            pending_reason = None
            pending_strength = 0.0

        # --- 2. intraday peak stop ---
        if pos == 1 and cur is not None and cur["stop"] > 0:
            s = float(cur["stop"])
            trig = peak * (1.0 - s)
            if low[t] <= trig:
                fill = trig if o[t] >= trig else o[t]
                close_trade(t, fill * (1.0 - cost), "intraday")
                exited_today = True
            else:
                peak = max(peak, h[t])

        nav[t] = cash + shares * c[t]
        held[t] = pos == 1

        # --- 3. close-time decisions ---
        if pos == 1:
            if not exited_today:
                if p[t] <= amv_stop:
                    close_trade(t, c[t] * (1.0 - cost), "amv1450")
                    nav[t] = cash
                    exited_today = True
                elif dive_arr[t]:
                    close_trade(t, c[t] * (1.0 - cost), "amv2d")
                    nav[t] = cash
                    exited_today = True
                elif ma_v[t] == ma_v[t] and amv_v[t] < ma_v[t]:
                    pending, pending_reason = "sell", "ma"
        else:
            hit, strength = sig(t)
            if hit and not exited_today:
                open_position(t, c[t] * (1.0 + cost), "1450", strength, cash)
            elif hit:
                pending, pending_reason, pending_strength = "buy", "next-open", strength

    if pos == 1 and cur is not None:
        px_ = c[-1] * (1.0 - cost)
        cur.update(exit_date=idx[-1], exit_px=px_, exit_why="eod")
        cur["ret"] = (shares * px_) / cur["cash0"] - 1.0
        trades.append(cur)

    trade_frame = pd.DataFrame(trades, columns=_TRADE_COLUMNS) if trades else pd.DataFrame(columns=_TRADE_COLUMNS)
    return pd.Series(nav, index=idx), pd.Series(held, index=idx), trade_frame


# --------------------------------------------------------------------------- #
# result assembly
# --------------------------------------------------------------------------- #
def _date_text(value: Any) -> str:
    if hasattr(value, "strftime"):
        return value.strftime("%Y%m%d")
    return str(value).replace("-", "")[:8]


def entry_reason(entry_why: str) -> str:
    return "signal"


def exit_reason(exit_why: str) -> str:
    text = str(exit_why)
    if text in _REASON_BY_EXIT:
        return _REASON_BY_EXIT[text]
    if text.startswith("ma"):
        return "ma_break"
    return "signal"


def summarize_run(
    nav: pd.Series,
    held: pd.Series,
    trades: pd.DataFrame,
    *,
    initial_cash: float = DEFAULT_INITIAL_CASH,
) -> dict[str, float | int]:
    """Full CONTRACT §4 metric block for a unit-NAV run."""
    values = [float(v) * float(initial_cash) for v in nav]
    round_trips = [float(r) for r in trades["ret"]] if len(trades) else []
    mean_equity = float(np.mean(values)) if values else 0.0
    years = max((len(values) - 1) / 252.0, 1e-9)
    traded_amount = 0.0
    if len(trades) and mean_equity > 0:
        for row in trades.itertuples():
            traded_amount += float(row.cash0) * float(initial_cash)
            traded_amount += float(row.cash0) * float(initial_cash) * (1.0 + float(row.ret))
    turnover = traded_amount / mean_equity / years if mean_equity > 0 else 0.0
    return compute_metrics(
        MetricsInput(
            values=values,
            round_trip_returns=round_trips,
            exposure=float(held.mean()) if len(held) else 0.0,
            turnover=turnover,
        )
    )


def build_result(
    *,
    strategy_name: str,
    scope: MarketScope,
    asset: AssetRef,
    nav: pd.Series,
    held: pd.Series,
    trades: pd.DataFrame,
    initial_cash: float = DEFAULT_INITIAL_CASH,
    cost_bps: float = 2.0,
    payload: Mapping[str, Any] | None = None,
) -> StrategyResult:
    values = [float(v) * float(initial_cash) for v in nav]
    drawdowns = drawdown_series(values)
    equity_curve = [
        EquityPoint(
            trade_date=_date_text(trade_date),
            value=value,
            return_rate=value / float(initial_cash) - 1.0,
            drawdown=drawdown,
        )
        for trade_date, value, drawdown in zip(nav.index, values, drawdowns)
    ]

    cost = float(cost_bps) / 1e4
    records: list[TradeRecord] = []
    for row in trades.itertuples():
        cash0 = float(row.cash0)
        entry_px = float(row.entry_px)
        exit_px = float(row.exit_px)
        quantity = cash0 / entry_px
        buy_fee = cash0 * cost / (1.0 + cost)
        sell_amount = quantity * exit_px
        sell_fee = sell_amount * cost / (1.0 - cost) if cost < 1.0 else 0.0
        records.append(
            TradeRecord(
                trade_date=_date_text(row.entry_date),
                asset=asset,
                side="buy",
                price=entry_px,
                quantity=quantity,
                amount=cash0,
                fee=buy_fee,
                reason=entry_reason(str(row.entry_why)),
                cash_after=0.0,
                position_after=quantity,
            )
        )
        records.append(
            TradeRecord(
                trade_date=_date_text(row.exit_date),
                asset=asset,
                side="sell",
                price=exit_px,
                quantity=quantity,
                amount=sell_amount,
                fee=sell_fee,
                reason=exit_reason(str(row.exit_why)),
                cash_after=sell_amount,
                position_after=0.0,
                pnl=sell_amount - cash0,
            )
        )

    metrics = PerformanceMetrics(**summarize_run(nav, held, trades, initial_cash=initial_cash))
    return StrategyResult(
        strategy_name=strategy_name,
        scope=scope,
        payload=dict(payload or {}),
        equity_curve=equity_curve,
        trades=records,
        metrics=metrics,
    )


def _pick_asset(context: StrategyContext) -> AssetRef:
    if context.scope.assets:
        return context.scope.assets[0]
    return AssetRef(asset_type=AssetType.STOCK, code="512100.SH")


def _price_frame_from_context(context: StrategyContext, price_code: str) -> pd.DataFrame:
    """Pick the priced asset frame and normalize it to a DatetimeIndex."""
    market_data = context.market_data or {}
    if not market_data:
        msg = "market_data 为空：0AMV 策略需要价格数据（512100.SH）。"
        raise ValueError(msg)

    frame: pd.DataFrame | None = None
    selected_asset_key: str | None = None
    for asset in context.scope.assets or []:
        candidate = market_data.get(asset.key)
        if candidate is not None and not candidate.empty:
            frame = candidate
            selected_asset_key = asset.key
            break
    if frame is None:
        selected_asset_key, frame = next(iter(market_data.items()))
    if frame is None or frame.empty:
        msg = "market_data 中没有可用的价格序列。"
        raise ValueError(msg)

    raw_fingerprint = None
    try:
        raw_fingerprint = frame_sha256(frame)
    except Exception:
        # Evidence collection must not change the existing price transformation.
        pass
    data = frame.copy()
    data.attrs["_qbw_selected_asset_key"] = selected_asset_key
    data.attrs["_qbw_selected_raw_sha256"] = raw_fingerprint
    if "trade_date" in data.columns:
        raw = data["trade_date"].astype(str).str.replace("-", "", regex=False).str.slice(0, 8)
        data["__date__"] = pd.to_datetime(raw, format="%Y%m%d", errors="coerce")
        data = data.dropna(subset=["__date__"]).set_index("__date__")
    elif not isinstance(data.index, pd.DatetimeIndex):
        data.index = pd.to_datetime(data.index)
    data = data.sort_index()
    for column in ("open", "high", "low", "close"):
        data[column] = pd.to_numeric(data[column], errors="coerce")
    data = data.dropna(subset=["open", "high", "low", "close"])
    if data.empty:
        msg = f"价格序列 {price_code} 在所选区间内没有有效数据。"
        raise ValueError(msg)
    return data


# --------------------------------------------------------------------------- #
# strategy
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class AmvStrategy(BaseStrategy):
    """0AMV +4% entry / -2.3% & MA10 exits, ported from the reference engine."""

    name: str = "amv-0amv"
    price_code: str = DEFAULT_PRICE_CODE
    price_source: str = "auto"  # auto=用请求区间的行情库；reference=用 ..\amv_bt\data 的参考 CSV
    entry_threshold: float = 4.0
    entry_floor: float = 2.0
    peak_stop: float = 0.04
    ma_window: int = 10
    amv_stop: float = -2.3
    two_day_exit: float = 0.0
    two_day_floor: float = 0.0
    cost_bps: float = 2.0
    initial_cash: float = DEFAULT_INITIAL_CASH
    amv_path: str = DEFAULT_AMV_PATH
    calendar_path: str = DEFAULT_CALENDAR_PATH

    @classmethod
    def parameter_defaults(cls) -> dict[str, Any]:
        return dict(PARAMETER_DEFAULTS)

    def __repr__(self) -> str:
        return (
            f"AmvStrategy(price_code={self.price_code!r}, entry_threshold={self.entry_threshold}, "
            f"entry_floor={self.entry_floor}, peak_stop={self.peak_stop}, "
            f"ma_window={self.ma_window}, amv_stop={self.amv_stop}, "
            f"two_day_exit={self.two_day_exit}, two_day_floor={self.two_day_floor}, "
            f"cost_bps={self.cost_bps})"
        )

    def parameters(self) -> dict[str, Any]:
        return {field.name: getattr(self, field.name) for field in fields(self)}

    def run(self, context: StrategyContext) -> StrategyResult:
        px = None
        source_used = "warehouse"
        actual_price_source = "warehouse"
        reference_evidence: list[dict[str, Any]] = []
        if str(self.price_source).lower() in {"auto", "reference", "csv", "amv"}:
            try:
                px = load_price_frame(self.price_code)
            except (FileNotFoundError, OSError):
                px = None
            if px is not None:
                source_used = "reference"
                reference_evidence = list(px.attrs.get("_qbw_input_evidence", []))
                start = getattr(context.scope, "start_date", None)
                end = getattr(context.scope, "end_date", None)
                if start:
                    px = px.loc[pd.to_datetime(str(start), format="%Y%m%d") :]
                if end:
                    px = px.loc[: pd.to_datetime(str(end), format="%Y%m%d")]
        if px is None or px.empty:
            px = _price_frame_from_context(context, self.price_code)
            actual_price_source = "warehouse"
        else:
            actual_price_source = "reference"
        amv = load_amv_series(self.amv_path, self.calendar_path)
        observer = getattr(context, "input_observer", None)
        if callable(observer):
            event = {
                "schema_version": 1,
                "strategy": "amv-0amv",
                "price_source": actual_price_source,
                "frames": {"px": px, "amv": amv},
                "inputs": [
                    *(reference_evidence if actual_price_source == "reference" else []),
                    *list(amv.attrs.get("_qbw_input_evidence", [])),
                ],
            }
            try:
                observer(event)
            except Exception:
                # Provenance must not change the historical calculation.
                pass
        nav, held, trades = run_amv_backtest(
            px,
            amv,
            entry_threshold=self.entry_threshold,
            entry_floor=self.entry_floor,
            peak_stop=self.peak_stop,
            ma_window=self.ma_window,
            amv_stop=self.amv_stop,
            two_day_exit=self.two_day_exit,
            two_day_floor=self.two_day_floor,
            cost_bps=self.cost_bps,
        )
        asset = _pick_asset(context)
        payload = {
            "parameters": self.parameters(),
            "price_code": self.price_code,
            "price_source": source_used,
            "amv_source": str(resolve_amv_path(self.amv_path)),
            "price_rows": int(len(px)),
            "first_trade_date": _date_text(px.index[0]),
            "last_trade_date": _date_text(px.index[-1]),
            "trade_count": int(len(trades)),
        }
        return build_result(
            strategy_name=self.name,
            scope=context.scope,
            asset=asset,
            nav=nav,
            held=held,
            trades=trades,
            initial_cash=self.initial_cash,
            cost_bps=self.cost_bps,
            payload=payload,
        )


def configure_strategy(strategy: Any, params: Mapping[str, Any] | None) -> Any:
    """Return ``strategy`` with validated ``params`` applied (registry helper)."""
    if not params:
        return strategy
    if not hasattr(strategy, "__dataclass_fields__"):
        return strategy
    allowed = {field.name for field in fields(strategy)}
    unknown = sorted(set(params) - allowed)
    if unknown:
        msg = f"策略 {getattr(strategy, 'name', '?')} 不支持的参数：{unknown}"
        raise ValueError(msg)

    updates: dict[str, Any] = {}
    for key, value in params.items():
        current = getattr(strategy, key)
        if isinstance(current, bool):
            updates[key] = bool(value)
        elif isinstance(current, int):
            updates[key] = int(value)
        elif isinstance(current, float):
            updates[key] = float(value)
        elif isinstance(current, str):
            updates[key] = str(value)
        else:
            updates[key] = value
    return replace(strategy, **updates)
