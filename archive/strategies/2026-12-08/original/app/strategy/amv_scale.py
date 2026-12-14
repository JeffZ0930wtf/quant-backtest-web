"""0AMV 分批减仓变体（amv-scale）。

入场与 ``amv-0amv`` 完全一致（单日 ≥4%，或两日累计 ≥4% 且当日 ≥2%，
信号日收盘价买入）。出场改成三层：

1. **盘中峰值回撤** ``peak_stop`` → 全部卖出（与基准一致）；
2. **0AMV 跌破均线**（默认 MA10）→ 次日开盘全部卖出；
   若同一天 0AMV 单日跌幅也 ≤ ``amv_stop``，则当日收盘就全部卖出；
3. **0AMV 单日跌幅 ≤ ``amv_stop`` 但没跌破均线** → 不一次清仓，进入「分批」状态：
   之后每个**反弹日**按 ``1/tranches`` 卖出原始仓位的份额，卖满 ``tranches`` 次清空。
   ``rebound="amv"``（默认）把「0AMV 当日涨幅 > 0」算作反弹，
   ``rebound="price"`` 把「收盘价高于前一日」算作反弹。

分批期间若均线被跌破，无论还剩多少仓位都直接清空（规则 2 优先于规则 3）。
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Any, Mapping

import numpy as np
import pandas as pd

from app.strategy.amv import (
    DEFAULT_AMV_PATH,
    DEFAULT_CALENDAR_PATH,
    DEFAULT_INITIAL_CASH,
    DEFAULT_PRICE_CODE,
    PARAMETER_DEFAULTS,
    AmvStrategy,
    _date_text,
    _pick_asset,
    _price_frame_from_context,
    build_result,
    load_amv_series,
    load_price_frame,
    resolve_amv_path,
)

SCALE_TRADE_COLUMNS = [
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
    "scale_legs",
    "legs",
]

SCALE_PARAMETER_DEFAULTS: dict[str, Any] = {
    **PARAMETER_DEFAULTS,
    "tranches": 4,
    "rebound": "amv",
}


def _check_tranches(value: Any) -> int:
    try:
        tranches = int(value)
    except (TypeError, ValueError) as exc:
        msg = f"tranches 必须是 1~10 的整数，收到 {value!r}"
        raise ValueError(msg) from exc
    if not 1 <= tranches <= 10:
        msg = f"tranches 必须在 1~10 之间，收到 {tranches}"
        raise ValueError(msg)
    return tranches


def _check_rebound(value: Any) -> str:
    text = str(value or "amv").strip().lower()
    if text not in {"amv", "price"}:
        msg = f'rebound 只能是 "amv" 或 "price"，收到 {value!r}'
        raise ValueError(msg)
    return text


def run_amv_scale_backtest(
    px: pd.DataFrame,
    amv: pd.Series,
    *,
    entry_threshold: float = 4.0,
    entry_floor: float = 2.0,
    peak_stop: float = 0.04,
    ma_window: int = 10,
    amv_stop: float = -2.3,
    tranches: int = 4,
    rebound: str = "amv",
    cost_bps: float = 2.0,
) -> tuple[pd.Series, pd.Series, pd.DataFrame]:
    """Run the scale-out state machine; returns ``(nav, held, trades)``."""
    tranches = _check_tranches(tranches)
    rebound = _check_rebound(rebound)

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

    ent1 = np.nan_to_num(p, nan=-99.0) >= entry_threshold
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
    scaling = False

    def sig(t: int) -> tuple[bool, float]:
        if ent1[t]:
            return True, float(p[t])
        if ent_ex[t]:
            return True, float(p_two[t])
        return False, 0.0

    def open_position(t: int, px_: float, why: str, strength: float, cash0: float) -> None:
        nonlocal cash, shares, pos, cur, peak, scaling
        shares = cash0 / px_
        cash = 0.0
        pos = 1
        peak = px_ / (1.0 + cost)
        scaling = False
        cur = {
            "entry_date": idx[t],
            "entry_px": px_,
            "entry_why": why,
            "cash0": cash0,
            "str": strength,
            "stop": float(peak_stop) if peak_stop else 0.0,
            "shares0": shares,
            "legs": [],
        }

    def finish(t: int, px_: float, why: str) -> None:
        nonlocal pos, cur, peak, scaling, shares
        assert cur is not None
        cur.update(exit_date=idx[t], exit_px=px_, exit_why=why)
        cur["ret"] = cash / cur["cash0"] - 1.0
        if cur["legs"] and cur["shares0"]:
            # 多笔分批：明细里展示「平均净卖出价」，总收益仍按实际现金流计算
            cur["exit_px"] = round(float(cash / cur["shares0"]), 6)
        cur["scale_legs"] = len(cur["legs"])
        cur["legs"] = list(cur["legs"])
        trades.append(cur)
        cur = None
        pos = 0
        peak = 0.0
        scaling = False
        shares = 0.0

    def close_all(t: int, px_: float, why: str) -> None:
        nonlocal cash, shares
        cash += shares * px_
        shares = 0.0
        finish(t, px_, why)

    def sell_tranche(t: int, px_: float, why: str) -> None:
        nonlocal cash, shares
        assert cur is not None
        done = len(cur["legs"])
        portion = cur["shares0"] / tranches
        quantity = shares if done >= tranches - 1 else min(portion, shares)
        if quantity <= 0:
            return
        proceeds = quantity * px_
        cash += proceeds
        shares -= quantity
        cur["legs"].append(
            {
                "date": _date_text(idx[t]),
                "price": round(float(px_), 6),
                "fraction": round(float(quantity / cur["shares0"]), 6),
                "amount": round(float(proceeds), 2),
            }
        )
        if shares <= 1e-9:
            finish(t, px_, why)

    for t in range(n):
        exited_today = False

        # --- 1. fills from yesterday's close decision ---
        if pending is not None:
            if pending == "buy" and pos == 0:
                open_position(
                    t, o[t] * (1.0 + cost), pending_reason or "next-open", pending_strength, cash
                )
            elif pending == "sell" and pos == 1:
                close_all(t, o[t] * (1.0 - cost), pending_reason or "ma")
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
                close_all(t, fill * (1.0 - cost), "intraday")
                exited_today = True
            else:
                peak = max(peak, h[t])

        nav[t] = cash + shares * c[t]
        held[t] = pos == 1

        # --- 3. close-time decisions ---
        if pos == 1:
            if exited_today:
                continue
            broken = bool(ma_v[t] == ma_v[t]) and bool(amv_v[t] < ma_v[t])
            if p[t] <= amv_stop and broken:
                close_all(t, c[t] * (1.0 - cost), "amv_ma")
                nav[t] = cash
                continue
            if broken:
                pending, pending_reason = "sell", "ma"
                continue
            if p[t] <= amv_stop:
                scaling = True
            if scaling:
                if rebound == "amv":
                    up = bool(p[t] > 0)
                else:
                    up = bool(t > 0 and c[t] > c[t - 1])
                if up:
                    sell_tranche(t, c[t] * (1.0 - cost), "scale")
                    nav[t] = cash + shares * c[t]
        else:
            hit, strength = sig(t)
            if hit and not exited_today:
                open_position(t, c[t] * (1.0 + cost), "1450", strength, cash)
            elif hit:
                pending, pending_reason, pending_strength = "buy", "next-open", strength

    if pos == 1 and cur is not None:
        px_ = c[-1] * (1.0 - cost)
        cash += shares * px_
        shares = 0.0
        finish(n - 1 if n else 0, px_, "eod")

    frame = pd.DataFrame(trades, columns=SCALE_TRADE_COLUMNS) if trades else pd.DataFrame(
        columns=SCALE_TRADE_COLUMNS
    )
    return pd.Series(nav, index=idx), pd.Series(held, index=idx), frame


@dataclass(frozen=True)
class AmvScaleStrategy(AmvStrategy):
    """0AMV 入场 + 分批减仓出场（未破均线时按反弹分 3~4 次卖）。"""

    name: str = "amv-scale"
    tranches: int = 4
    rebound: str = "amv"

    @classmethod
    def parameter_defaults(cls) -> dict[str, Any]:
        return dict(SCALE_PARAMETER_DEFAULTS)

    def __repr__(self) -> str:
        return (
            f"AmvScaleStrategy(price_code={self.price_code!r}, tranches={self.tranches}, "
            f"rebound={self.rebound!r}, peak_stop={self.peak_stop}, ma_window={self.ma_window}, "
            f"amv_stop={self.amv_stop})"
        )

    def parameters(self) -> dict[str, Any]:
        return {field.name: getattr(self, field.name) for field in fields(self)}

    def run(self, context) -> Any:  # noqa: ANN001 - signature mirrors BaseStrategy
        px = None
        source_used = "warehouse"
        if str(self.price_source).lower() in {"auto", "reference", "csv", "amv"}:
            try:
                px = load_price_frame(self.price_code)
            except (FileNotFoundError, OSError):
                px = None
            if px is not None:
                source_used = "reference"
                start = getattr(context.scope, "start_date", None)
                end = getattr(context.scope, "end_date", None)
                if start:
                    px = px.loc[pd.to_datetime(str(start), format="%Y%m%d") :]
                if end:
                    px = px.loc[: pd.to_datetime(str(end), format="%Y%m%d")]
        if px is None or px.empty:
            px = _price_frame_from_context(context, self.price_code)
        amv = load_amv_series(self.amv_path, self.calendar_path)
        nav, held, trades = run_amv_scale_backtest(
            px,
            amv,
            entry_threshold=self.entry_threshold,
            entry_floor=self.entry_floor,
            peak_stop=self.peak_stop,
            ma_window=self.ma_window,
            amv_stop=self.amv_stop,
            tranches=self.tranches,
            rebound=self.rebound,
            cost_bps=self.cost_bps,
        )
        asset = _pick_asset(context)
        scaled = int((trades["scale_legs"] > 0).sum()) if len(trades) else 0
        legs_total = int(trades["scale_legs"].sum()) if len(trades) else 0
        payload = {
            "parameters": self.parameters(),
            "price_code": self.price_code,
            "price_source": source_used,
            "amv_source": str(resolve_amv_path(self.amv_path)),
            "price_rows": int(len(px)),
            "first_trade_date": _date_text(px.index[0]),
            "last_trade_date": _date_text(px.index[-1]),
            "trade_count": int(len(trades)),
            "scaled_trades": scaled,
            "scale_legs": legs_total,
            "exit_breakdown": _exit_breakdown(trades),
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


def _exit_breakdown(trades: pd.DataFrame) -> dict[str, int]:
    if not len(trades):
        return {}
    counts: dict[str, int] = {}
    for why in trades["exit_why"]:
        key = str(why)
        counts[key] = counts.get(key, 0) + 1
    return counts


def configure_scale_strategy(strategy: AmvScaleStrategy, params: Mapping[str, Any] | None) -> Any:
    """``configure_strategy`` + tranches/rebound 校验。"""
    from dataclasses import replace

    if not params:
        return strategy
    checked = dict(params)
    if "tranches" in checked:
        checked["tranches"] = _check_tranches(checked["tranches"])
    if "rebound" in checked:
        checked["rebound"] = _check_rebound(checked["rebound"])
    allowed = {field.name for field in fields(strategy)}
    unknown = sorted(set(checked) - allowed)
    if unknown:
        msg = f"策略 {strategy.name} 不支持的参数：{unknown}"
        raise ValueError(msg)
    updates: dict[str, Any] = {}
    for key, value in checked.items():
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


__all__ = [
    "AmvScaleStrategy",
    "SCALE_PARAMETER_DEFAULTS",
    "SCALE_TRADE_COLUMNS",
    "configure_scale_strategy",
    "run_amv_scale_backtest",
]

_ = (DEFAULT_AMV_PATH, DEFAULT_CALENDAR_PATH, DEFAULT_INITIAL_CASH, DEFAULT_PRICE_CODE)
