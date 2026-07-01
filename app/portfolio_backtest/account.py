from __future__ import annotations

from dataclasses import dataclass, field

from app.market.scope import AssetRef
from app.portfolio_backtest.models import (
    PortfolioPosition,
    PortfolioTrade,
    PositionSnapshot,
    PositionSnapshotItem,
)


@dataclass
class PortfolioAccount:
    initial_cash: float = 1.0
    cash: float = field(init=False)
    positions: dict[str, PortfolioPosition] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.cash = self.initial_cash

    def rebalance(
        self,
        target_weights: dict[str, float],
        execution_prices: dict[str, float],
        assets: dict[str, AssetRef],
        trade_date: str,
    ) -> list[PortfolioTrade]:
        current_value = self.value(execution_prices)
        trades: list[PortfolioTrade] = []
        all_keys = sorted(set(self.positions) | set(target_weights))
        for asset_key in all_keys:
            price = execution_prices[asset_key]
            target_value = current_value * target_weights.get(asset_key, 0.0)
            position = self.positions.get(asset_key)
            current_quantity = position.quantity if position else 0.0
            current_amount = current_quantity * price
            delta_amount = target_value - current_amount
            if abs(delta_amount) < 1e-10:
                continue

            quantity = abs(delta_amount) / price
            if delta_amount > 0:
                self.cash -= delta_amount
                self.positions[asset_key] = PortfolioPosition(
                    asset=assets[asset_key],
                    quantity=current_quantity + quantity,
                )
                trades.append(_trade(trade_date, assets[asset_key], "buy", price, quantity, delta_amount))
            else:
                self.cash += abs(delta_amount)
                remaining = current_quantity - quantity
                if remaining <= 1e-10:
                    self.positions.pop(asset_key, None)
                else:
                    self.positions[asset_key] = PortfolioPosition(
                        asset=assets[asset_key],
                        quantity=remaining,
                    )
                trades.append(_trade(trade_date, assets[asset_key], "sell", price, quantity, abs(delta_amount)))

        self.cash = round(self.cash, 10)
        return trades

    def value(self, close_prices: dict[str, float]) -> float:
        total = self.cash
        for asset_key, position in self.positions.items():
            total += position.quantity * close_prices[asset_key]
        return round(total, 10)

    def snapshot(
        self,
        close_prices: dict[str, float],
        assets: dict[str, AssetRef],
        trade_date: str,
    ) -> PositionSnapshot:
        total_value = self.value(close_prices)
        items: list[PositionSnapshotItem] = []
        for asset_key in sorted(self.positions):
            position = self.positions[asset_key]
            close_price = close_prices[asset_key]
            market_value = round(position.quantity * close_price, 10)
            weight = round(market_value / total_value, 10) if total_value else 0.0
            items.append(
                PositionSnapshotItem(
                    asset=assets[asset_key],
                    quantity=round(position.quantity, 10),
                    close_price=close_price,
                    market_value=market_value,
                    weight=weight,
                )
            )
        return PositionSnapshot(
            trade_date=trade_date,
            cash=round(self.cash, 10),
            total_value=total_value,
            positions=items,
        )


def _trade(
    trade_date: str,
    asset: AssetRef,
    side: str,
    price: float,
    quantity: float,
    amount: float,
) -> PortfolioTrade:
    return PortfolioTrade(
        trade_date=trade_date,
        asset=asset,
        side=side,  # type: ignore[arg-type]
        price=price,
        quantity=round(quantity, 10),
        amount=round(amount, 10),
    )
