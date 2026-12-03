"""成交分析：把逐笔成交还原成回合，给出分布与最好/最差交割单。

用于回测结果页的固定展示项（不依赖具体策略，只要成交是「整笔买卖」）。
"""

from __future__ import annotations

import re
import statistics
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

BINS: Sequence[Tuple[float, float, str]] = (
    (-100.0, -10.0, "≤ −10%"),
    (-10.0, -5.0, "−10% ~ −5%"),
    (-5.0, -3.0, "−5% ~ −3%"),
    (-3.0, -2.0, "−3% ~ −2%"),
    (-2.0, -1.0, "−2% ~ −1%"),
    (-1.0, 0.0, "−1% ~ 0"),
    (0.0, 1.0, "0 ~ +1%"),
    (1.0, 2.0, "+1% ~ +2%"),
    (2.0, 3.0, "+2% ~ +3%"),
    (3.0, 5.0, "+3% ~ +5%"),
    (5.0, 10.0, "+5% ~ +10%"),
    (10.0, 20.0, "+10% ~ +20%"),
    (20.0, 1e9, "≥ +20%"),
)


def _asset_code(trade: Any) -> str:
    asset = getattr(trade, "asset", None)
    return str(getattr(asset, "code", asset) or "")


def _asset_type(trade: Any) -> str:
    asset = getattr(trade, "asset", None)
    return str(getattr(asset, "asset_type", "") or "")


def _parse_day(value: Any) -> Optional[datetime]:
    """把 20200102 / 2020-01-02 / 2020-01-02T... 解析成 datetime。"""
    text = str(value or "").strip()
    digits = re.sub(r"[^0-9]", "", text.split("T")[0].split(" ")[0])[:8]
    if len(digits) != 8:
        return None
    try:
        return datetime.strptime(digits, "%Y%m%d")
    except ValueError:
        return None


def _days_between(start: Any, end: Any) -> Optional[int]:
    """自然日天数（含首日不重复计数），解析失败返回 None。"""
    begin = _parse_day(start)
    finish = _parse_day(end)
    if begin is None or finish is None:
        return None
    return max((finish - begin).days, 0)


def _round_trips(trades: Iterable[Any]) -> List[Dict[str, Any]]:
    """按 FIFO 配对买卖，产出回合列表（含交割单字段）。"""
    open_lots: Dict[str, List[Dict[str, Any]]] = {}
    trips: List[Dict[str, Any]] = []
    for trade in trades:
        code = _asset_code(trade)
        side = str(getattr(trade, "side", "")).lower()
        quantity = abs(float(getattr(trade, "quantity", 0.0) or 0.0))
        price = float(getattr(trade, "price", 0.0) or 0.0)
        amount = float(getattr(trade, "amount", 0.0) or 0.0)
        fee = float(getattr(trade, "fee", 0.0) or 0.0)
        if quantity <= 0 or price <= 0:
            continue
        if side == "buy":
            open_lots.setdefault(code, []).append(
                {
                    "entry_date": str(getattr(trade, "trade_date", "")),
                    "entry_price": price,
                    "quantity": quantity,
                    "cost": amount + fee,
                    "fee": fee,
                    "asset_type": _asset_type(trade),
                }
            )
        elif side == "sell":
            remaining = quantity
            proceeds_total = amount - fee
            fee_is_proportional = amount > 0
            for lot in open_lots.get(code, []):
                if remaining <= 1e-9:
                    break
                take = min(remaining, lot["quantity"])
                if take <= 1e-9:
                    continue
                share = take / lot["quantity"]
                cost_part = lot["cost"] * share
                proceeds_part = proceeds_total * (take / quantity) if fee_is_proportional else take * price
                ret = proceeds_part / cost_part - 1.0 if cost_part > 0 else 0.0
                trips.append(
                    {
                        "code": code,
                        "asset_type": lot["asset_type"],
                        "entry_date": lot["entry_date"],
                        "exit_date": str(getattr(trade, "trade_date", "")),
                        "entry_price": round(lot["entry_price"], 4),
                        "exit_price": round(price, 4),
                        "quantity": round(take, 2),
                        "cost": round(cost_part, 2),
                        "proceeds": round(proceeds_part, 2),
                        "pnl": round(proceeds_part - cost_part, 2),
                        "return_pct": round(ret * 100.0, 4),
                        "fee": round(lot["fee"] * share + fee * (take / quantity), 2),
                        "exit_reason": str(getattr(trade, "reason", "") or ""),
                        "days": _days_between(
                            lot["entry_date"], str(getattr(trade, "trade_date", ""))
                        ),
                    }
                )
                lot["quantity"] -= take
                lot["cost"] -= cost_part
                remaining -= take
            kept = [lot for lot in open_lots.get(code, []) if lot["quantity"] > 1e-9]
            if kept:
                open_lots[code] = kept
            else:
                open_lots.pop(code, None)
    return trips


def _percentile(values: Sequence[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = (len(ordered) - 1) * q
    low = int(pos)
    high = min(low + 1, len(ordered) - 1)
    frac = pos - low
    return ordered[low] * (1 - frac) + ordered[high] * frac


def analyze_trades(trades: Optional[Iterable[Any]]) -> Dict[str, Any]:
    """返回回测结果页固定展示用的成交分析块。"""
    trips = _round_trips(list(trades or []))
    returns = [trip["return_pct"] for trip in trips]
    pnls = [trip["pnl"] for trip in trips]
    wins = [value for value in returns if value > 0]
    losses = [value for value in returns if value <= 0]
    gross_win = sum(value for value in pnls if value > 0)
    gross_loss = abs(sum(value for value in pnls if value < 0))

    buckets = []
    for low, high, label in BINS:
        count = sum(1 for value in returns if low < value <= high)
        if low <= -100.0:
            count = sum(1 for value in returns if value <= high)
        buckets.append({"label": label, "from": low, "to": high, "count": count})

    best = max(trips, key=lambda item: item["return_pct"]) if trips else None
    worst = min(trips, key=lambda item: item["return_pct"]) if trips else None

    stats = {
        "trades": len(trips),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(len(wins) / len(trips), 4) if trips else 0.0,
        "avg_return": round(statistics.fmean(returns), 4) if returns else 0.0,
        "median_return": round(_percentile(returns, 0.5), 4) if returns else 0.0,
        "std_return": round(statistics.pstdev(returns), 4) if len(returns) > 1 else 0.0,
        "best_return": round(max(returns), 4) if returns else 0.0,
        "worst_return": round(min(returns), 4) if returns else 0.0,
        "p05": round(_percentile(returns, 0.05), 4) if returns else 0.0,
        "p25": round(_percentile(returns, 0.25), 4) if returns else 0.0,
        "p75": round(_percentile(returns, 0.75), 4) if returns else 0.0,
        "p95": round(_percentile(returns, 0.95), 4) if returns else 0.0,
        "avg_win": round(statistics.fmean(wins), 4) if wins else 0.0,
        "avg_loss": round(statistics.fmean(losses), 4) if losses else 0.0,
        "profit_factor": round(gross_win / gross_loss, 4) if gross_loss > 0 else None,
        "total_pnl": round(sum(pnls), 2) if pnls else 0.0,
    }
    return {
        "stats": stats,
        "histogram": buckets,
        "best_trade": best,
        "worst_trade": worst,
        "sample": trips[-50:],
    }
