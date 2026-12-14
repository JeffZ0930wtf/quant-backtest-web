"""Book-separated cash and position ledger owned by BacktestEngine."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from app.market.scope import AssetRef


@dataclass(frozen=True)
class PositionView:
    asset: str
    book_id: str
    quantity: float
    sellable_quantity: float
    entry_price: float
    cost_basis: float
    entry_date: str
    peak: float
    last_price: float


@dataclass
class Position:
    asset: AssetRef
    book_id: str
    quantity: float
    sellable_quantity: float
    entry_value: float
    cost_basis: float
    entry_date: str
    peak: float
    last_price: float
    round_trip_cost: float
    round_trip_proceeds: float = 0.0

    @property
    def entry_price(self) -> float:
        return self.entry_value / self.quantity if self.quantity else 0.0

    def view(self) -> PositionView:
        return PositionView(
            asset=self.asset.key,
            book_id=self.book_id,
            quantity=self.quantity,
            sellable_quantity=self.sellable_quantity,
            entry_price=self.entry_price,
            cost_basis=self.cost_basis,
            entry_date=self.entry_date,
            peak=self.peak,
            last_price=self.last_price,
        )


class Account:
    """A single ledger with isolated cash balances for each strategy book."""

    def __init__(self, initial_cash: float, books: tuple[tuple[str, float], ...]) -> None:
        self.initial_cash = float(initial_cash)
        self.cash_by_book = {book_id: self.initial_cash * weight for book_id, weight in books}
        allocated = sum(self.cash_by_book.values())
        self.unassigned_cash = self.initial_cash - allocated
        self.positions: dict[tuple[str, str], Position] = {}

    def cash(self, book_id: str | None = None) -> float:
        if book_id is None:
            return self.unassigned_cash + sum(self.cash_by_book.values())
        try:
            return self.cash_by_book[book_id]
        except KeyError as exc:
            raise ValueError(f"unknown book: {book_id}") from exc

    def position(self, asset: str, book_id: str = "main") -> PositionView | None:
        position = self.positions.get((book_id, asset))
        return position.view() if position else None

    def position_record(self, asset: str, book_id: str) -> Position | None:
        return self.positions.get((book_id, asset))

    def position_views(self, book_id: str | None = None) -> tuple[PositionView, ...]:
        return tuple(
            position.view()
            for (active_book, _), position in self.positions.items()
            if book_id is None or active_book == book_id
        )

    def equity(
        self,
        book_id: str | None = None,
        prices: Mapping[tuple[str, str], float] | None = None,
    ) -> float:
        if book_id is None:
            total = self.cash()
        else:
            total = self.cash(book_id)
        for (active_book, asset), position in self.positions.items():
            if book_id is not None and active_book != book_id:
                continue
            price = (prices or {}).get((active_book, asset), position.last_price)
            total += position.quantity * price
        return total

    def buy(
        self,
        asset: AssetRef,
        book_id: str,
        trade_date: str,
        price: float,
        quantity: float,
        fee: float,
    ) -> Position:
        if quantity <= 0:
            raise ValueError("buy quantity must be positive")
        total = price * quantity + fee
        available = self.cash(book_id)
        if total > available + 1e-7:
            raise ValueError("insufficient book cash")
        self.cash_by_book[book_id] -= total
        key = (book_id, asset.key)
        position = self.positions.get(key)
        if position is None:
            position = Position(
                asset=asset,
                book_id=book_id,
                quantity=quantity,
                sellable_quantity=quantity,
                entry_value=price * quantity,
                cost_basis=total,
                entry_date=trade_date,
                peak=price,
                last_price=price,
                round_trip_cost=total,
            )
            self.positions[key] = position
        else:
            position.quantity += quantity
            position.sellable_quantity += quantity
            position.entry_value += price * quantity
            position.cost_basis += total
            position.peak = max(position.peak, price)
            position.round_trip_cost += total
        return position

    def sell(
        self,
        asset: str,
        book_id: str,
        quantity: float,
        price: float,
        fee: float,
    ) -> tuple[Position | None, float, float | None]:
        key = (book_id, asset)
        position = self.positions.get(key)
        if position is None or quantity <= 0:
            return position, 0.0, None
        quantity = min(quantity, position.sellable_quantity, position.quantity)
        if quantity <= 0:
            return position, 0.0, None
        old_quantity = position.quantity
        basis = position.cost_basis * (quantity / old_quantity)
        raw_basis = position.entry_value * (quantity / old_quantity)
        proceeds = price * quantity - fee
        position.round_trip_proceeds += proceeds
        pnl = proceeds - basis
        self.cash_by_book[book_id] += proceeds
        position.quantity -= quantity
        position.sellable_quantity = max(0.0, position.sellable_quantity - quantity)
        position.cost_basis -= basis
        position.entry_value -= raw_basis
        if position.quantity <= 1e-9:
            total_cost = position.round_trip_cost
            trip_return = position.round_trip_proceeds / total_cost - 1.0 if total_cost else 0.0
            self.positions.pop(key, None)
            return None, pnl, trip_return
        return position, pnl, None

    def mark(self, prices: Mapping[tuple[str, str], float], highs: Mapping[tuple[str, str], float]) -> None:
        for key, position in self.positions.items():
            price = prices.get(key)
            if price is not None and price > 0:
                position.last_price = price
            high = highs.get(key)
            if high is not None and high > 0:
                position.peak = max(position.peak, high)

    def snapshot(self, trade_date: str) -> dict[str, object]:
        books: dict[str, dict[str, object]] = {}
        for book_id in self.cash_by_book:
            holdings = [p for (active, _), p in self.positions.items() if active == book_id]
            books[book_id] = {
                "cash": round(self.cash(book_id), 6),
                "equity": round(self.equity(book_id), 6),
                "positions": [
                    {
                        "asset": p.asset.key,
                        "quantity": round(p.quantity, 6),
                        "market_value": round(p.quantity * p.last_price, 6),
                        "cost_basis": round(p.cost_basis, 6),
                    }
                    for p in holdings
                ],
            }
        return {
            "trade_date": trade_date,
            "cash": round(self.cash(), 6),
            "equity": round(self.equity(), 6),
            "unassigned_cash": round(self.unassigned_cash, 6),
            "books": books,
        }


__all__ = ["Account", "Position", "PositionView"]
