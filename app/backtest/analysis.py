"""成交分析：统计引擎持仓回合，并把未平仓与成交行分开。"""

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
    asset_type = getattr(asset, "asset_type", "")
    return str(getattr(asset_type, "value", asset_type) or "")


def _asset_key(trade: Any) -> str:
    asset = getattr(trade, "asset", None)
    key = getattr(asset, "key", None)
    if isinstance(key, str) and key:
        return key
    code = _asset_code(trade)
    asset_type = _asset_type(trade)
    return f"{asset_type}:{code}" if asset_type else code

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


def _position_lifecycles(trades: Sequence[Any]) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """按引擎的持仓生命周期汇总成交；部分卖出只在持仓归零时形成已平仓回合。"""
    positions: Dict[Tuple[str, str], Dict[str, Any]] = {}
    trips: List[Dict[str, Any]] = []
    for trade in trades:
        code = _asset_code(trade)
        asset_key = _asset_key(trade)
        book_id = str(getattr(trade, "book_id", "main") or "main")
        identity = (book_id, asset_key)
        side = str(getattr(trade, "side", "")).lower()
        quantity = abs(float(getattr(trade, "quantity", 0.0) or 0.0))
        price = float(getattr(trade, "price", 0.0) or 0.0)
        amount = float(getattr(trade, "amount", 0.0) or 0.0)
        fee = float(getattr(trade, "fee", 0.0) or 0.0)
        if not code or quantity <= 0 or price <= 0:
            continue

        if side == "buy":
            gross_amount = amount if amount > 0 else price * quantity
            position = positions.get(identity)
            if position is None:
                position = {
                    "book_id": book_id,
                    "asset": asset_key,
                    "code": code,
                    "asset_type": _asset_type(trade),
                    "entry_date": str(getattr(trade, "trade_date", "")),
                    "entry_quantity": 0.0,
                    "entry_value": 0.0,
                    "quantity": 0.0,
                    "cost_basis": 0.0,
                    "round_trip_cost": 0.0,
                    "round_trip_proceeds": 0.0,
                    "entry_fees": 0.0,
                    "exit_fees": 0.0,
                    "exit_value": 0.0,
                    "exit_quantity": 0.0,
                    "exit_date": "",
                    "exit_reason": "",
                }
                positions[identity] = position
            position["entry_quantity"] += quantity
            position["entry_value"] += gross_amount
            position["quantity"] += quantity
            position["cost_basis"] += gross_amount + fee
            position["round_trip_cost"] += gross_amount + fee
            position["entry_fees"] += fee
            continue

        if side != "sell":
            continue
        position = positions.get(identity)
        if position is None or position["quantity"] <= 1e-9:
            continue
        quantity_before = position["quantity"]
        sold = min(quantity, quantity_before)
        share = sold / quantity_before
        cost_part = position["cost_basis"] * share
        entry_value_part = position["entry_value"] * share
        gross_proceeds = amount * (sold / quantity) if amount > 0 else price * sold
        sell_fee = fee * (sold / quantity)
        net_proceeds = gross_proceeds - sell_fee
        position["quantity"] -= sold
        position["cost_basis"] -= cost_part
        position["entry_value"] -= entry_value_part
        position["round_trip_proceeds"] += net_proceeds
        position["exit_fees"] += sell_fee
        position["exit_value"] += gross_proceeds
        position["exit_quantity"] += sold
        position["exit_date"] = str(getattr(trade, "trade_date", ""))
        position["exit_reason"] = str(getattr(trade, "reason", "") or "")

        if position["quantity"] <= 1e-9:
            cost = position["round_trip_cost"]
            proceeds = position["round_trip_proceeds"]
            ret = proceeds / cost - 1.0 if cost > 0 else 0.0
            trips.append(
                {
                    "book_id": position["book_id"],
                    "asset": position["asset"],
                    "code": code,
                    "asset_type": position["asset_type"],
                    "entry_date": position["entry_date"],
                    "exit_date": position["exit_date"],
                    "entry_price": round((position["round_trip_cost"] - position["entry_fees"]) / position["entry_quantity"], 4) if position["entry_quantity"] else 0.0,
                    "exit_price": round(
                        position["exit_value"] / position["exit_quantity"], 4
                    ) if position["exit_quantity"] else 0.0,
                    "quantity": round(position["entry_quantity"], 2),
                    "cost": round(cost, 2),
                    "proceeds": round(proceeds, 2),
                    "pnl": round(proceeds - cost, 2),
                    "return_pct": round(ret * 100.0, 4),
                    "fee": round(position["entry_fees"] + position["exit_fees"], 2),
                    "exit_reason": position["exit_reason"],
                    "days": _days_between(position["entry_date"], position["exit_date"]),
                }
            )
            del positions[identity]

    open_positions = [
        {
            "book_id": position["book_id"],
            "asset": position["asset"],
            "code": position["code"],
            "asset_type": position["asset_type"],
            "entry_date": position["entry_date"],
            "entry_price": round(position["entry_value"] / position["quantity"], 4)
            if position["quantity"] else 0.0,
            "quantity": round(position["quantity"], 2),
            "cost_basis": round(position["cost_basis"], 2),
        }
        for position in positions.values()
        if position["quantity"] > 1e-9
    ]
    return trips, open_positions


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
    """返回固定展示用成交分析，分开已平仓回合、成交行和期末持仓。"""
    rows = list(trades or [])
    trips, open_positions = _position_lifecycles(rows)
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
    closed_count = len(trips)
    stats = {
        "trades": closed_count,
        "closed_round_trips": closed_count,
        "fill_count": len(rows),
        "open_position_count": len(open_positions),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(len(wins) / closed_count, 4) if closed_count else 0.0,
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
        "open_positions": open_positions,
    }
