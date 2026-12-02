from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

TRADING_DAYS = 252


@dataclass(frozen=True)
class MetricsInput:
    values: Sequence[float]
    round_trip_returns: Sequence[float]
    exposure: float
    turnover: float


def compute_metrics(data: MetricsInput) -> dict[str, float | int]:
    """Derive the full performance block from an equity curve.

    All ratios are decimals (0.16 == +16%) and ``max_drawdown`` is **negative**.
    """
    values = [float(v) for v in data.values if v is not None]
    if len(values) < 2 or values[0] <= 0:
        return {
            "initial_value": values[0] if values else 0.0,
            "final_value": values[-1] if values else 0.0,
            "total_return": 0.0,
            "cagr": 0.0,
            "max_drawdown": 0.0,
            "volatility": 0.0,
            "sharpe": 0.0,
            "sortino": 0.0,
            "calmar": 0.0,
            "exposure": 0.0,
            "turnover": 0.0,
            "trade_count": len(data.round_trip_returns),
            "win_rate": 0.0,
            "avg_trade_return": 0.0,
            "profit_factor": 0.0,
        }

    initial, final = values[0], values[-1]
    total_return = final / initial - 1.0
    years = max((len(values) - 1) / TRADING_DAYS, 1e-9)
    # 样本不足一个季度时不做年化，直接返回区间收益（避免把 3 天 +12% 年化成 32000%）。
    if years < 0.25:
        cagr = total_return
    else:
        cagr = (final / initial) ** (1.0 / years) - 1.0 if final > 0 else -1.0

    rets: list[float] = []
    for prev, cur in zip(values, values[1:]):
        if prev > 0:
            rets.append(cur / prev - 1.0)

    mean_r = sum(rets) / len(rets) if rets else 0.0
    var = sum((r - mean_r) ** 2 for r in rets) / (len(rets) - 1) if len(rets) > 1 else 0.0
    vol = math.sqrt(var) * math.sqrt(TRADING_DAYS)
    sharpe = (mean_r / math.sqrt(var) * math.sqrt(TRADING_DAYS)) if var > 0 else 0.0

    downside = [r for r in rets if r < 0]
    dvar = sum((r - 0.0) ** 2 for r in downside) / len(downside) if downside else 0.0
    sortino = (mean_r / math.sqrt(dvar) * math.sqrt(TRADING_DAYS)) if dvar > 0 else 0.0

    peak = values[0]
    max_dd = 0.0
    for v in values:
        peak = max(peak, v)
        if peak > 0:
            max_dd = min(max_dd, v / peak - 1.0)

    calmar = (cagr / abs(max_dd)) if max_dd < 0 else 0.0

    trips = [float(r) for r in data.round_trip_returns]
    wins = [r for r in trips if r > 0]
    losses = [r for r in trips if r < 0]
    win_rate = len(wins) / len(trips) if trips else 0.0
    avg_trade = sum(trips) / len(trips) if trips else 0.0
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    profit_factor = (gross_win / gross_loss) if gross_loss > 0 else (float("inf") if gross_win > 0 else 0.0)

    return {
        "initial_value": round(initial, 10),
        "final_value": round(final, 10),
        "total_return": round(total_return, 10),
        "cagr": round(cagr, 10),
        "max_drawdown": round(max_dd, 10),
        "volatility": round(vol, 10),
        "sharpe": round(sharpe, 10),
        "sortino": round(sortino, 10),
        "calmar": round(calmar, 10),
        "exposure": round(float(data.exposure), 10),
        "turnover": round(float(data.turnover), 10),
        "trade_count": len(trips),
        "win_rate": round(win_rate, 10),
        "avg_trade_return": round(avg_trade, 10),
        "profit_factor": round(float(profit_factor), 10) if profit_factor != float("inf") else 999.0,
    }


def drawdown_series(values: Sequence[float]) -> list[float]:
    peak = float(values[0]) if values else 0.0
    out: list[float] = []
    for v in values:
        peak = max(peak, float(v))
        out.append((float(v) / peak - 1.0) if peak > 0 else 0.0)
    return out
