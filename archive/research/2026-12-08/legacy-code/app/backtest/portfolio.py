from __future__ import annotations

from dataclasses import dataclass, field

from app.backtest.costs import DEFAULT_COST, TradeCost
from app.backtest.models import IgnoredSignal, Signal
from app.market.scope import AssetRef
from app.strategy.base import TradeRecord


@dataclass
class Position:
    quantity: float = 0.0
    entry_price: float = 0.0
    entry_cost: float = 0.0
    entry_date: str = ""
    peak_price: float = 0.0

    def update_peak(self, price: float) -> None:
        self.peak_price = max(self.peak_price, price)


@dataclass
class Portfolio:
    """Single-position portfolio with A-share execution rules.

    - 100 股整手（``TradeCost.lot_size``）
    - 佣金 / 印花税 / 滑点（``TradeCost``）
    - 记录每笔回合的净盈亏，供绩效统计使用
    """

    initial_cash: float = 1_000_000.0
    cost: TradeCost = field(default_factory=lambda: DEFAULT_COST)

    cash: float = field(init=False)
    position: Position = field(default_factory=Position, init=False)
    round_trips: list[float] = field(default_factory=list, init=False)
    gross_turnover: float = field(default=0.0, init=False)
    _ignored_signals: list[IgnoredSignal] = field(default_factory=list, init=False)

    def __post_init__(self) -> None:
        self.cash = float(self.initial_cash)

    # ---------------------------------------------------------------- views
    @property
    def position_quantity(self) -> float:
        return self.position.quantity

    @property
    def ignored_signals(self) -> list[dict[str, object]]:
        return [item.to_dict() for item in self._ignored_signals]

    def value(self, *, close_price: float) -> float:
        return self.cash + self.position.quantity * close_price

    # ---------------------------------------------------------------- trades
    def buy_all(
        self,
        asset: AssetRef,
        *,
        trade_date: str,
        execution_price: float,
        reason: str = "signal",
    ) -> TradeRecord | None:
        """Buy as many whole lots as the cash allows."""
        if self.cash <= 0:
            self._ignore(asset, trade_date, Signal.BUY, "no_cash")
            return None

        fill = self.cost.buy_fill_price(execution_price)
        quantity = self.cost.affordable_quantity(self.cash, fill)
        if quantity <= 0:
            self._ignore(asset, trade_date, Signal.BUY, "insufficient_cash_for_lot")
            return None

        amount = quantity * fill
        fee = self.cost.buy_fee(amount)
        self.cash -= amount + fee
        self.position = Position(
            quantity=quantity,
            entry_price=fill,
            entry_cost=amount + fee,
            entry_date=trade_date,
            peak_price=fill,
        )
        self.gross_turnover += amount
        return TradeRecord(
            trade_date=trade_date,
            asset=asset,
            side="buy",
            price=fill,
            quantity=quantity,
            amount=amount,
            fee=fee,
            reason=reason,
            cash_after=self.cash,
            position_after=self.position.quantity,
        )

    def sell_all(
        self,
        asset: AssetRef,
        *,
        trade_date: str,
        execution_price: float,
        reason: str = "signal",
    ) -> TradeRecord | None:
        if self.position.quantity <= 0:
            self._ignore(asset, trade_date, Signal.SELL, "no_position")
            return None

        fill = self.cost.sell_fill_price(execution_price)
        quantity = self.position.quantity
        amount = quantity * fill
        fee = self.cost.sell_fee(amount)
        proceeds = amount - fee

        pnl = proceeds - self.position.entry_cost
        basis = self.position.entry_cost if self.position.entry_cost > 0 else amount
        self.round_trips.append(pnl / basis)

        self.cash += proceeds
        self.position = Position()
        self.gross_turnover += amount
        return TradeRecord(
            trade_date=trade_date,
            asset=asset,
            side="sell",
            price=fill,
            quantity=quantity,
            amount=amount,
            fee=fee,
            reason=reason,
            cash_after=self.cash,
            position_after=0.0,
            pnl=pnl,
        )

    # ---------------------------------------------------------------- utils
    def mark(self, price: float) -> None:
        if self.position.quantity > 0:
            self.position.update_peak(price)

    def ignore(self, asset: AssetRef, trade_date: str, signal: Signal, reason: str) -> None:
        self._ignore(asset, trade_date, signal, reason)

    def _ignore(self, asset: AssetRef, trade_date: str, signal: Signal, reason: str) -> None:
        self._ignored_signals.append(
            IgnoredSignal(trade_date=trade_date, asset=asset, signal=signal, reason=reason)
        )
