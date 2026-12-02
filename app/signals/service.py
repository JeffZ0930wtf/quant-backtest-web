"""Daily signal service for the 0AMV strategy.

The service replays the *entire* history up to a given trading day with the
same state machine that produced the backtest, then reports:

* today's position (and the entry that created it),
* what the model decided on the last bar,
* what is queued for the next open (e.g. a MA10 break),
* the numbers behind the decision (0AMV day change, two-day sum, MA10, peak
  drawdown since entry),
* whether the price data is stale,
* and a reconciliation against a manually maintained ledger.

Replaying from scratch is deliberate: it makes the daily state a pure function
of the data, so a missed day cannot corrupt the position.  The ledger exists
only to compare "what the model thinks" with "what you actually hold".
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

from app.core.config import PROJECT_ROOT, Settings, get_settings
from app.strategy.amv import (
    DEFAULT_PRICE_CODE,
    run_amv_backtest,
    load_amv_series,
    load_price_frame,
    summarize_run,
)

DEFAULT_PARAMS: dict[str, Any] = {
    "entry_threshold": 4.0,
    "entry_floor": 2.0,
    "peak_stop": 0.04,
    "ma_window": 10,
    "amv_stop": -2.3,
    "cost_bps": 2.0,
}

EXIT_TEXT = {
    "intraday": "持仓峰值回撤 4%（盘中）",
    "ma": "0AMV 跌破 MA10（次日开盘）",
    "amv1450": "0AMV 单日 ≤ −2.3%（14:50 当日收盘）",
    "eod": "期末平仓",
}

ENTRY_TEXT = {
    "day": "0AMV 单日 ≥ +4%",
    "two": "0AMV 两日累计 ≥ +4% 且当日 ≥ +2%",
}


@dataclass(frozen=True)
class SignalPaths:
    """Where signal records and the ledger live."""

    signal_dir: Path
    ledger_path: Path


def signal_paths(settings: Settings | None = None) -> SignalPaths:
    active = settings or get_settings()
    root = active.paths.result_dir
    if not root.is_absolute():
        root = PROJECT_ROOT / root
    return SignalPaths(
        signal_dir=root / "signals",
        ledger_path=root / "state" / "ledger.json",
    )


def _load_ledger(paths: SignalPaths) -> dict[str, Any]:
    if not paths.ledger_path.exists():
        return {"in_position": False, "entry_date": None, "entry_price": None, "note": ""}
    try:
        return json.loads(paths.ledger_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"in_position": False, "entry_date": None, "entry_price": None, "note": ""}


def write_ledger(
    payload: Mapping[str, Any], settings: Settings | None = None
) -> dict[str, Any]:
    """Persist the manual ledger (what you *actually* hold)."""
    paths = signal_paths(settings)
    paths.ledger_path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "in_position": bool(payload.get("in_position", False)),
        "entry_date": payload.get("entry_date") or None,
        "entry_price": float(payload["entry_price"]) if payload.get("entry_price") else None,
        "note": str(payload.get("note") or ""),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    paths.ledger_path.write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return record


def read_ledger(settings: Settings | None = None) -> dict[str, Any]:
    return _load_ledger(signal_paths(settings))


def _entry_prices(px: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Open / close series with a graceful fallback when ``open`` is missing."""
    close = px["close"].astype(float)
    open_ = px["open"].astype(float) if "open" in px.columns else close
    return open_, close


def _as_dict(value: Any) -> Any:
    if isinstance(value, (np.floating, np.integer)):
        return value.item()
    return value


def compute_signal(
    as_of: str | date | None = None,
    *,
    price_code: str = DEFAULT_PRICE_CODE,
    params: Mapping[str, Any] | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Replay history up to ``as_of`` and describe today's decision."""
    config = dict(DEFAULT_PARAMS)
    config.update({k: v for k, v in (params or {}).items() if v is not None})

    amv = load_amv_series()
    px = load_price_frame(price_code)
    if as_of is not None:
        cutoff = pd.Timestamp(as_of)
        px = px.loc[:cutoff]
    if px.empty:
        msg = f"在 {as_of} 之前没有可用价格数据。"
        raise ValueError(msg)

    nav, held, trades = run_amv_backtest(px, amv, **config)
    last = px.index[-1]
    last_text = str(last.date())
    open_, close = _entry_prices(px)

    # ``held[t]`` is "long at the start of bar t", and the engine liquidates any
    # still-open position on the final bar with the bookkeeping reason ``eod``.
    # Both conventions have to be unwound before reporting a live position.
    last_trade = trades.iloc[-1] if len(trades) else None
    exited_today = bool(
        last_trade is not None
        and str(last_trade["exit_date"])[:10] == last_text
        and str(last_trade["exit_why"]) != "eod"
    )
    kept_at_end = bool(
        last_trade is not None
        and str(last_trade["exit_date"])[:10] == last_text
        and str(last_trade["exit_why"]) == "eod"
    )
    bought_today = bool(
        last_trade is not None and str(last_trade["entry_date"])[:10] == last_text
    )
    in_position = (bool(held.iloc[-1]) and not exited_today) or bought_today

    # ---- today's action -------------------------------------------------- #
    if bought_today and not exited_today:
        action, action_text, reason = "buy", "今日收盘买入", "entry"
    elif exited_today:
        action, action_text, reason = "sell", "今日已清仓", str(last_trade["exit_why"])
    elif in_position:
        action, action_text, reason = "hold", "继续持有", ""
    else:
        action, action_text, reason = "flat", "空仓等待", ""

    # ---- entry bookkeeping ----------------------------------------------- #
    entry_index: int | None = None
    entry_date = None
    entry_price = None
    entry_text = ""
    if in_position and last_trade is not None and (bought_today or kept_at_end):
        entry_date = str(last_trade["entry_date"])[:10]
        stamp = pd.Timestamp(entry_date)
        if stamp in px.index:
            entry_index = int(px.index.get_loc(stamp))
        why = str(last_trade["entry_why"])
        if entry_index is not None:
            entry_price = float(
                close.iloc[entry_index] if why == "1450" else open_.iloc[entry_index]
            )
        entry_text = (
            "信号日 14:50 后按收盘价买入" if why == "1450" else "信号次日开盘买入"
        )

    peak_price = None
    peak_drawdown = None
    holding_days = None
    unrealized = None
    if entry_index is not None:
        window = px.iloc[entry_index:]
        highs = (
            window["high"].astype(float)
            if "high" in window.columns
            else window["close"].astype(float)
        )
        peak_price = float(max(float(highs.max()), entry_price or 0.0))
        peak_drawdown = float(close.iloc[-1] / peak_price - 1.0)
        holding_days = int(len(px) - 1 - entry_index)
        unrealized = float(close.iloc[-1] / (entry_price or np.nan) - 1.0)

    # ---- signal inputs on the last bar ----------------------------------- #
    pct = (amv.pct_change() * 100.0).reindex(px.index)
    two = (pct + pct.shift(1)).reindex(px.index)
    ma = amv.rolling(int(config["ma_window"])).mean().reindex(px.index)
    amv_v = amv.reindex(px.index)

    p_today = float(pct.iloc[-1]) if not np.isnan(pct.iloc[-1]) else float("nan")
    two_today = float(two.iloc[-1]) if not np.isnan(two.iloc[-1]) else float("nan")
    ma_today = float(ma.iloc[-1]) if not np.isnan(ma.iloc[-1]) else float("nan")
    amv_today = float(amv_v.iloc[-1]) if not np.isnan(amv_v.iloc[-1]) else float("nan")

    single_hit = bool(p_today >= float(config["entry_threshold"]))
    two_hit = bool(
        two_today >= float(config["entry_threshold"]) and p_today >= float(config["entry_floor"])
    )
    entry_signal = single_hit or two_hit
    ma_broken = bool(np.isfinite(ma_today) and np.isfinite(amv_today) and amv_today < ma_today)
    amv_stop_hit = bool(p_today <= float(config["amv_stop"])) if np.isfinite(p_today) else False
    peak_stop_hit = bool(
        peak_drawdown is not None and peak_drawdown <= -float(config["peak_stop"])
    )

    # ---- what is queued for the next open -------------------------------- #
    order: dict[str, Any] | None = None
    if in_position and ma_broken:
        order = {
            "side": "sell",
            "when": "next_open",
            "reason": "ma",
            "reason_text": EXIT_TEXT["ma"],
        }

    # ---- data freshness --------------------------------------------------- #
    today = pd.Timestamp.now().normalize()
    lag_days = int((today - last.normalize()).days)
    fresh = lag_days <= 4
    freshness_text = (
        "行情已是最新"
        if fresh
        else f"行情最后一天 {last.date()}，落后 {lag_days} 天（需先同步数据再决策）"
    )

    ledger = read_ledger(settings)
    reconcile = {
        "model_in_position": in_position,
        "ledger_in_position": bool(ledger.get("in_position")),
        "match": bool(ledger.get("in_position")) == in_position,
        "ledger_entry_date": ledger.get("entry_date"),
        "ledger_updated_at": ledger.get("updated_at"),
    }

    record: dict[str, Any] = {
        "as_of": str(last.date()),
        "price_code": price_code,
        "params": {key: _as_dict(value) for key, value in config.items()},
        "position": {
            "in_position": in_position,
            "entry_date": entry_date,
            "entry_price": entry_price,
            "peak_price": peak_price,
            "peak_drawdown": peak_drawdown,
            "close": float(close.iloc[-1]),
            "unrealized_return": unrealized,
            "holding_days": holding_days,
        },
        "action": action,
        "action_text": action_text,
        "reason": reason,
        "reason_text": entry_text if action == "buy" else EXIT_TEXT.get(reason, ""),
        "entry_text": entry_text,
        "signal": {
            "amv_pct": p_today,
            "amv_two_day": two_today,
            "amv_level": amv_today,
            "ma": ma_today,
            "ma_broken": ma_broken,
            "entry_single_hit": single_hit,
            "entry_two_day_hit": two_hit,
            "entry_signal": entry_signal,
            "amv_stop_hit": amv_stop_hit,
            "peak_stop_hit": peak_stop_hit,
        },
        "next_order": order,
        "data": {
            "last_bar": str(last.date()),
            "lag_days": lag_days,
            "fresh": fresh,
            "message": freshness_text,
        },
        "ledger": ledger,
        "reconcile": reconcile,
        "run_metrics": summarize_run(nav, held, trades),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "bars": int(len(px)),
        "trades": int(len(trades)),
    }
    return record


def save_signal(record: Mapping[str, Any], settings: Settings | None = None) -> Path:
    """Write ``signals/<as_of>.json`` and refresh the index (idempotent)."""
    paths = signal_paths(settings)
    paths.signal_dir.mkdir(parents=True, exist_ok=True)
    target = paths.signal_dir / f"{record['as_of']}.json"
    target.write_text(
        json.dumps(record, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )

    index_path = paths.signal_dir / "index.json"
    entries: list[dict[str, Any]] = []
    if index_path.exists():
        try:
            entries = json.loads(index_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            entries = []
    entries = [item for item in entries if item.get("as_of") != record["as_of"]]
    entries.append(
        {
            "as_of": record["as_of"],
            "action": record["action"],
            "in_position": record["position"]["in_position"],
            "generated_at": record["generated_at"],
            "data_fresh": record["data"]["fresh"],
        }
    )
    entries.sort(key=lambda item: item["as_of"])
    index_path.write_text(
        json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return target


def load_signal(as_of: str, settings: Settings | None = None) -> dict[str, Any] | None:
    paths = signal_paths(settings)
    target = paths.signal_dir / f"{as_of}.json"
    if not target.exists():
        return None
    try:
        return json.loads(target.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def list_signals(limit: int = 40, settings: Settings | None = None) -> list[dict[str, Any]]:
    paths = signal_paths(settings)
    index_path = paths.signal_dir / "index.json"
    if not index_path.exists():
        return []
    try:
        entries = json.loads(index_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    entries.sort(key=lambda item: item["as_of"], reverse=True)
    return entries[: max(1, int(limit))]


def latest_signal(settings: Settings | None = None) -> dict[str, Any] | None:
    entries = list_signals(limit=1, settings=settings)
    if not entries:
        return None
    return load_signal(entries[0]["as_of"], settings=settings)


def run_daily(
    as_of: str | date | None = None,
    *,
    price_code: str = DEFAULT_PRICE_CODE,
    params: Mapping[str, Any] | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Compute and persist today's signal (the scheduled job calls this)."""
    record = compute_signal(as_of, price_code=price_code, params=params, settings=settings)
    save_signal(record, settings=settings)
    return record
