from __future__ import annotations

from app.backtest.models import IgnoredSignal, Signal
from app.market.scope import AssetRef
from app.strategy.base import TradeRecord


class Portfolio:
    def __init__(self, initial_cash: float = 1.0) -> None:
        self.cash = initial_cash
        self.position_quantity = 0.0
        self._ignored_signals: list[IgnoredSignal] = []

    @property
    def ignored_signals(self) -> list[dict[str, object]]:
        return [item.to_dict() for item in self._ignored_signals]

    def buy_all(
        self,
        asset: AssetRef,
        *,
        trade_date: str,
        execution_price: float,
    ) -> TradeRecord | None:
        if self.cash <= 0:
            self._ignored_signals.append(
                IgnoredSignal(
                    trade_date=trade_date,
                    asset=asset,
                    signal=Signal.BUY,
                    reason="no_cash",
                )
            )
            return None

        amount = self.cash
        quantity = amount / execution_price
        self.cash = 0.0
        self.position_quantity += quantity
        return TradeRecord(
            trade_date=trade_date,
            asset=asset,
            side="buy",
            price=execution_price,
            quantity=quantity,
            amount=amount,
        )

    def sell_all(
        self,
        asset: AssetRef,
        *,
        trade_date: str,
        execution_price: float,
    ) -> TradeRecord | None:
        if self.position_quantity <= 0:
            self._ignored_signals.append(
                IgnoredSignal(
                    trade_date=trade_date,
                    asset=asset,
                    signal=Signal.SELL,
                    reason="no_position",
                )
            )
            return None

        quantity = self.position_quantity
        amount = quantity * execution_price
        self.position_quantity = 0.0
        self.cash = amount
        return TradeRecord(
            trade_date=trade_date,
            asset=asset,
            side="sell",
            price=execution_price,
            quantity=quantity,
            amount=amount,
        )

    def value(self, *, close_price: float) -> float:
        return self.cash + (self.position_quantity * close_price)
