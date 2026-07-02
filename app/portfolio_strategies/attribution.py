from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.portfolio_backtest.models import PortfolioTrade, PositionSnapshot


@dataclass(frozen=True)
class AssetContributionResult:
    asset_contributions: list[dict[str, Any]]
    best_asset: dict[str, Any] | None
    worst_asset: dict[str, Any] | None
    warnings: list[str]


def calculate_asset_contributions(
    trades: list[PortfolioTrade],
    positions: list[PositionSnapshot],
) -> AssetContributionResult:
    if not trades:
        return AssetContributionResult(asset_contributions=[], best_asset=None, worst_asset=None, warnings=[])

    stats: dict[str, dict[str, Any]] = {}
    net_quantities: dict[str, float] = {}
    for trade in trades:
        key = trade.asset.key
        item = stats.setdefault(
            key,
            {
                "asset": trade.asset.model_dump(mode="json"),
                "buy_amount": 0.0,
                "sell_amount": 0.0,
                "ending_market_value": 0.0,
                "first_trade_date": trade.trade_date,
                "last_trade_date": trade.trade_date,
            },
        )
        item["first_trade_date"] = min(str(item["first_trade_date"]), trade.trade_date)
        item["last_trade_date"] = max(str(item["last_trade_date"]), trade.trade_date)
        if trade.side == "buy":
            item["buy_amount"] += trade.amount
            net_quantities[key] = net_quantities.get(key, 0.0) + trade.quantity
        else:
            item["sell_amount"] += trade.amount
            net_quantities[key] = net_quantities.get(key, 0.0) - trade.quantity

    final_values = _final_market_values(positions)
    warnings: list[str] = []
    for key, quantity in sorted(net_quantities.items()):
        if quantity <= 1e-10:
            continue
        if key not in final_values:
            warnings.append(f"Ending market value is missing for open position: {key}")

    for key, value in final_values.items():
        if key in stats:
            stats[key]["ending_market_value"] = value

    contributions = [_finalize_contribution(item) for item in stats.values()]
    contributions.sort(key=lambda item: item["pnl"], reverse=True)
    return AssetContributionResult(
        asset_contributions=contributions,
        best_asset=contributions[0] if contributions else None,
        worst_asset=min(contributions, key=lambda item: item["pnl"]) if contributions else None,
        warnings=warnings,
    )


def _final_market_values(positions: list[PositionSnapshot]) -> dict[str, float]:
    if not positions:
        return {}
    final = positions[-1]
    return {item.asset.key: item.market_value for item in final.positions}


def _finalize_contribution(item: dict[str, Any]) -> dict[str, Any]:
    buy_amount = round(float(item["buy_amount"]), 10)
    sell_amount = round(float(item["sell_amount"]), 10)
    ending_market_value = round(float(item["ending_market_value"]), 10)
    pnl = round(sell_amount + ending_market_value - buy_amount, 10)
    return_rate = round(pnl / buy_amount, 10) if buy_amount else None
    return {
        "asset": item["asset"],
        "buy_amount": buy_amount,
        "sell_amount": sell_amount,
        "ending_market_value": ending_market_value,
        "pnl": pnl,
        "return_rate": return_rate,
        "first_trade_date": item["first_trade_date"],
        "last_trade_date": item["last_trade_date"],
    }
