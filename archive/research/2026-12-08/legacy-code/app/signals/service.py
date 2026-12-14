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
import logging
import math
import os
import re
import tempfile
import threading
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

from app.core.config import PROJECT_ROOT, Settings, get_settings
from app.signals.configuration import SignalConfigurationStore
from app.strategy.catalog import fingerprints_for
from app.strategy.resolution import resolve_strategy_configuration
from app.strategy.versions import (
    ConfigurationValidationError,
)
from app.strategy.amv import (
    DEFAULT_PRICE_CODE,
    run_amv_backtest,
    load_amv_series,
    load_price_frame,
    summarize_run,
)
from app.tasks.service import TaskService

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

_SIGNAL_RUN_ID = re.compile(r"^sig_[0-9a-f]{32}$")
_SIGNAL_BACKTEST_PARAMETER_ALLOWLIST = frozenset(DEFAULT_PARAMS) | {
    "two_day_exit",
    "two_day_floor",
}
_SIGNAL_PUBLICATION_LOCK = threading.RLock()
_LOGGER = logging.getLogger(__name__)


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
    _workflow_context: dict[str, Any] | None = None,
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
    if _workflow_context is not None:
        _workflow_context.update(
            {
                "terminal_eod_bookkeeping": kept_at_end,
                "entry_reason": str(last_trade["entry_why"]) if last_trade is not None and in_position else None,
            }
        )
    return record


def run_signal(
    settings: Settings,
    tasks: TaskService,
    *,
    as_of: str | None = None,
    configuration_id: str | None = None,
    revision: str | None = None,
    use_binding: bool = False,
    price_code: str | None = None,
    params: dict[str, Any] | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    """Run one daily signal workflow against legacy inputs or a pinned revision."""
    if type(use_binding) is not bool or type(persist) is not bool:
        raise ValueError("use_binding and persist must be booleans")
    if configuration_id is not None and use_binding:
        raise ValueError("configuration_id cannot be combined with use_binding")
    if revision is not None and configuration_id is None:
        raise ValueError("revision requires configuration_id")
    if configuration_id is not None and (price_code is not None or params):
        raise ValueError("Saved configuration cannot be combined with price_code or params")
    if use_binding and (price_code is not None or params):
        raise ValueError("use_binding cannot be combined with price_code or params")

    signal_run_id = f"sig_{uuid.uuid4().hex}"
    task_input: dict[str, Any] = {
        "as_of": as_of,
        "configuration_id": configuration_id,
        "revision": revision,
        "use_binding": use_binding,
    }
    task = None
    try:
        task = tasks.create(
            "signal",
            task_input,
            persist=persist,
            legacy_ref={"kind": "signal", "id": signal_run_id},
        )
        tasks.start(task.task_id)
        resolved = None
        selected_id = configuration_id
        selected_revision = revision
        if use_binding:
            binding = SignalConfigurationStore(settings.paths.result_dir).get()
            if binding is not None:
                selected_id = binding["configuration_id"]
                selected_revision = binding["revision"]
        if selected_id is not None:
            resolved = resolve_strategy_configuration(selected_id, selected_revision)
            _require_signal_capability(resolved)

        if resolved is None:
            effective_params = dict(DEFAULT_PARAMS)
            effective_params.update(
                {key: value for key, value in (params or {}).items() if value is not None}
            )
            effective_price_code = DEFAULT_PRICE_CODE if price_code is None else price_code
            strategy_id = "builtin:amv-0amv"
            source_fingerprint, engine_fingerprint = fingerprints_for(
                strategy_id,
                kind="builtin",
                engine="unified",
            )
            calculation_params = params
        else:
            saved_params = resolved.params
            effective_params = {
                **DEFAULT_PARAMS,
                **{key: saved_params[key] for key in DEFAULT_PARAMS if key in saved_params},
            }
            effective_price_code = str(saved_params.get("price_code", DEFAULT_PRICE_CODE))
            strategy_id = resolved.strategy_id
            source_fingerprint = resolved.source_fingerprint
            engine_fingerprint = resolved.engine_fingerprint
            calculation_params = effective_params

        workflow_context: dict[str, Any] = {}
        record = compute_signal(
            as_of,
            price_code=effective_price_code,
            params=calculation_params,
            settings=settings,
            _workflow_context=workflow_context,
        )
        _apply_workflow_exit_text(record, effective_params)
        backtest_request = None
        backtest_association = {
            "available": False,
            "reason": "signal_not_persisted",
        }
        if persist:
            backtest_request = _signal_backtest_request(
                record,
                effective_params,
                effective_price_code,
                resolved,
            )
            backtest_request["signal_run_id"] = signal_run_id
            backtest_association = {"available": True, "reason": None}
        record.update(
            {
                "signal_run_id": signal_run_id,
                "task_id": task.task_id,
                "configuration_id": resolved.configuration_id if resolved is not None else None,
                "revision": resolved.revision if resolved is not None else None,
                "strategy_id": strategy_id,
                "source_fingerprint": source_fingerprint,
                "engine_fingerprint": engine_fingerprint,
                "price_source": "reference",
                "explanation": _signal_explanation(record, effective_params, workflow_context),
                "backtest_request": backtest_request,
                "backtest_association": backtest_association,
            }
        )
        record = _json_safe(record)
        summary = {
            "as_of": record["as_of"],
            "action": record["action"],
            "in_position": bool(record["position"]["in_position"]),
        }
        result_ref = {"kind": "signal", "id": signal_run_id} if persist else None
        if persist:
            with _SIGNAL_PUBLICATION_LOCK:
                publication_snapshot = _persist_signal_run(record, settings)
                try:
                    tasks.succeed(task.task_id, result_ref=result_ref, summary=summary)
                except Exception as exc:
                    _restore_signal_publication(publication_snapshot, exc)
                    raise
        else:
            tasks.succeed(task.task_id, result_ref=result_ref, summary=summary)
        return record
    except Exception as exc:
        if task is not None:
            try:
                tasks.fail(task.task_id, exc)
            except Exception as task_failure:
                _note_recovery_problem(exc, "task failure transition", task_failure)
        raise


def run_bound_daily(
    settings: Settings | None = None,
    tasks: TaskService | None = None,
    *,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Scheduler adapter that always observes the currently pinned binding."""
    active_settings = settings or get_settings()
    task_service = tasks or TaskService(active_settings.paths.result_dir)
    return run_signal(active_settings, task_service, as_of=as_of, use_binding=True)


def load_signal_run(signal_run_id: str, settings: Settings | None = None) -> dict[str, Any] | None:
    if not isinstance(signal_run_id, str) or not _SIGNAL_RUN_ID.fullmatch(signal_run_id):
        return None
    with _SIGNAL_PUBLICATION_LOCK:
        run_dir = signal_paths(settings).signal_dir / "runs"
        target = run_dir / f"{signal_run_id}.json"
        try:
            value = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(value, dict) or value.get("signal_run_id") != signal_run_id:
            return None
        return value


def _require_signal_capability(resolved: Any) -> None:
    if resolved.capabilities.get("signal") is True and not resolved.signal_blockers:
        return
    blocker = resolved.signal_blockers[0] if resolved.signal_blockers else None
    detail = blocker.get("message") if isinstance(blocker, dict) else None
    raise ConfigurationValidationError(
        str(detail or "Saved strategy configuration does not support daily signals")
    )


def _signal_explanation(
    record: Mapping[str, Any],
    params: Mapping[str, Any],
    workflow_context: Mapping[str, Any],
) -> dict[str, Any]:
    signal = record["signal"]
    position = record["position"]
    threshold = float(params["entry_threshold"])
    floor = float(params["entry_floor"])
    ma_value = signal.get("ma")
    peak_stop = -float(params["peak_stop"])
    inputs = [
        _explanation_input(
            "amv_pct", signal.get("amv_pct"), ">=", threshold, signal.get("entry_single_hit")
        ),
        _explanation_input(
            "amv_two_day", signal.get("amv_two_day"), ">=", threshold,
            _compare(signal.get("amv_two_day"), ">=", threshold),
        ),
        _explanation_input(
            "amv_pct", signal.get("amv_pct"), ">=", floor,
            _compare(signal.get("amv_pct"), ">=", floor),
        ),
        _explanation_input(
            "amv_level", signal.get("amv_level"), "<", ma_value, signal.get("ma_broken")
        ),
        _explanation_input(
            "amv_pct", signal.get("amv_pct"), "<=", float(params["amv_stop"]),
            signal.get("amv_stop_hit"),
        ),
        _explanation_input(
            "peak_drawdown", position.get("peak_drawdown"), "<=", peak_stop,
            signal.get("peak_stop_hit"),
        ),
    ]
    action = record.get("action")
    reason = record.get("reason") or workflow_context.get("entry_reason")
    timing_note = None
    if workflow_context.get("terminal_eod_bookkeeping"):
        entry_timing = record.get("entry_text")
        timing_note = "期末平仓仅为回测终点记账，模型仍报告持仓。"
        if entry_timing:
            timing_note = f"{entry_timing}；{timing_note}"
        reason = "terminal_eod_bookkeeping"
    elif record.get("next_order"):
        order = record["next_order"]
        reason = order.get("reason")
        order_text = order.get("reason_text")
        timing_note = f"下一笔订单计划在 {order['when']} 执行。"
        if order_text:
            timing_note = f"{order_text}；{timing_note}"
    elif action == "buy":
        timing_note = record.get("entry_text") or None
    elif action == "sell":
        timing_note = record.get("reason_text") or None
    elif action == "hold":
        timing_note = "当前持仓由模型历史信号重放确认；手工台账单独记录。"
    elif action == "flat":
        timing_note = "当前模型为空仓；手工台账单独记录。"
    return {
        "action": action,
        "reason": reason,
        "timing_note": timing_note,
        "inputs": inputs,
    }


def _apply_workflow_exit_text(record: dict[str, Any], params: Mapping[str, Any]) -> None:
    if record.get("action") == "sell":
        record["reason_text"] = _workflow_exit_text(str(record.get("reason") or ""), params)
    next_order = record.get("next_order")
    if isinstance(next_order, dict):
        next_order["reason_text"] = _workflow_exit_text(str(next_order.get("reason") or ""), params)


def _workflow_exit_text(reason: str, params: Mapping[str, Any]) -> str:
    if reason == "intraday":
        percent = abs(float(params.get("peak_stop", DEFAULT_PARAMS["peak_stop"]))) * 100.0
        if percent == 4.0:
            return EXIT_TEXT[reason]
        return f"持仓峰值回撤 {_format_number(percent)}%（盘中）"
    if reason == "ma":
        window = int(params.get("ma_window", DEFAULT_PARAMS["ma_window"]))
        if window == 10:
            return EXIT_TEXT[reason]
        return f"0AMV 跌破 MA{window}（次日开盘）"
    if reason == "amv1450":
        stop = float(params.get("amv_stop", DEFAULT_PARAMS["amv_stop"]))
        if stop == -2.3:
            return EXIT_TEXT[reason]
        sign = "−" if stop < 0 else ""
        return f"0AMV 单日 ≤ {sign}{_format_number(abs(stop))}%（14:50 当日收盘）"
    return EXIT_TEXT.get(reason, "")


def _format_number(value: float) -> str:
    return f"{value:.8f}".rstrip("0").rstrip(".")


def _explanation_input(
    name: str,
    value: Any,
    operator: str,
    threshold: Any,
    hit: Any,
) -> dict[str, Any]:
    safe_value = _finite_number(value)
    safe_threshold = _finite_number(threshold)
    safe_hit = bool(hit) if hit is not None and safe_value is not None and safe_threshold is not None else None
    return {
        "name": name,
        "value": safe_value,
        "operator": operator,
        "threshold": safe_threshold,
        "hit": safe_hit,
    }


def _compare(value: Any, operator: str, threshold: float) -> bool | None:
    number = _finite_number(value)
    if number is None:
        return None
    return number >= threshold if operator == ">=" else number <= threshold


def _finite_number(value: Any) -> int | float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _signal_backtest_request(
    record: Mapping[str, Any],
    params: Mapping[str, Any],
    price_code: str,
    resolved: Any | None,
) -> dict[str, Any]:
    request: dict[str, Any] = {
        # MarketScope accepts YYYYMMDD while legacy signal records expose ISO dates.
        "end_date": pd.Timestamp(str(record["as_of"])).strftime("%Y%m%d"),
        "initial_cash": 1_000_000.0,
        "adjust": "qfq",
    }
    if resolved is not None:
        request.update(
            {
                "configuration_id": resolved.configuration_id,
                "revision": resolved.revision,
            }
        )
        return request
    safe_params = {
        key: value
        for key, value in params.items()
        if key in _SIGNAL_BACKTEST_PARAMETER_ALLOWLIST and value is not None
    }
    safe_params["price_code"] = price_code
    request["strategy"] = {"name": "amv-0amv", "params": safe_params}
    request["universe"] = []
    return request


def _json_safe(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return float(value) if math.isfinite(float(value)) else None
    if isinstance(value, (datetime, date, pd.Timestamp)):
        return value.isoformat()
    return value


def _persist_signal_run(
    record: Mapping[str, Any], settings: Settings
) -> dict[Path, bytes | None]:
    paths = signal_paths(settings)
    run_dir = paths.signal_dir / "runs"
    target = run_dir / f"{record['signal_run_id']}.json"
    if not _SIGNAL_RUN_ID.fullmatch(str(record["signal_run_id"])) or target.exists():
        raise ValueError("Signal run identifier is invalid")
    date_path = paths.signal_dir / f"{record['as_of']}.json"
    index_path = paths.signal_dir / "index.json"
    snapshot = _capture_signal_publication((target, date_path, index_path))
    try:
        _atomic_json_write(target, record)
        save_signal(record, settings=settings)
    except Exception as exc:
        _restore_signal_publication(snapshot, exc)
        raise
    return snapshot


def _capture_signal_publication(paths: tuple[Path, ...]) -> dict[Path, bytes | None]:
    snapshot: dict[Path, bytes | None] = {}
    for path in paths:
        snapshot[path] = path.read_bytes() if path.is_file() else None
    return snapshot


def _restore_signal_publication(
    snapshot: Mapping[Path, bytes | None], original_error: BaseException
) -> None:
    for path, previous_bytes in reversed(tuple(snapshot.items())):
        try:
            if previous_bytes is None:
                if path.exists():
                    path.unlink()
            else:
                _atomic_bytes_write(path, previous_bytes)
        except Exception as recovery_error:  # noqa: BLE001 - retain original workflow failure
            _note_recovery_problem(original_error, "signal publication rollback", recovery_error)


def _note_recovery_problem(
    original_error: BaseException,
    operation: str,
    recovery_error: BaseException,
) -> None:
    note = f"{operation} was incomplete; the original signal error is preserved"
    add_note = getattr(original_error, "add_note", None)
    if callable(add_note):
        add_note(note)
    _LOGGER.error(
        "Signal recovery incomplete (%s; original=%s; recovery=%s)",
        operation,
        type(original_error).__name__,
        type(recovery_error).__name__,
    )


def _atomic_json_write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temp_path = Path(temporary)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except Exception:
        try:
            temp_path.unlink()
        except OSError:
            pass
        raise


def _atomic_bytes_write(path: Path, value: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temp_path = Path(temporary)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(value)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except Exception:
        try:
            temp_path.unlink()
        except OSError:
            pass
        raise


def save_signal(record: Mapping[str, Any], settings: Settings | None = None) -> Path:
    """Write ``signals/<as_of>.json`` and refresh the index (idempotent)."""
    paths = signal_paths(settings)
    target = paths.signal_dir / f"{record['as_of']}.json"
    index_path = paths.signal_dir / "index.json"
    with _SIGNAL_PUBLICATION_LOCK:
        snapshot = _capture_signal_publication((target, index_path))
        try:
            _atomic_json_write(target, _json_safe(record))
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
            _atomic_json_write(index_path, entries)
        except Exception as exc:
            _restore_signal_publication(snapshot, exc)
            raise
    return target


def load_signal(as_of: str, settings: Settings | None = None) -> dict[str, Any] | None:
    with _SIGNAL_PUBLICATION_LOCK:
        paths = signal_paths(settings)
        target = paths.signal_dir / f"{as_of}.json"
        if not target.exists():
            return None
        try:
            return json.loads(target.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None


def list_signals(limit: int = 40, settings: Settings | None = None) -> list[dict[str, Any]]:
    with _SIGNAL_PUBLICATION_LOCK:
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
    with _SIGNAL_PUBLICATION_LOCK:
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
