"""Pure daily OHLC matching rules; proposals never mutate Account."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Literal

from app.backtest.costs import TradeCost
from app.backtest.orders import ExecutionPolicy, Order


@dataclass(frozen=True)
class MarketView:
    phase: str
    trade_date: str
    bar_present: bool
    price: float | None
    open_price: float | None
    high: float | None
    low: float | None
    volume: float | None


@dataclass(frozen=True)
class AccountView:
    cash: float
    position_quantity: float
    sellable_quantity: float


@dataclass(frozen=True)
class ExecutionProposal:
    action: Literal["fill", "wait", "reject"]
    price: float | None = None
    quantity: float = 0.0
    fee: float = 0.0
    reason: str | None = None
    remaining_quantity: float = 0.0


class DailyOhlcExactModel:
    """Evaluate daily market intents without touching the engine's ledger."""

    def evaluate(
        self,
        order: Order,
        market: MarketView,
        account: AccountView,
        policy: ExecutionPolicy,
        *,
        fee_rate: float,
        requested_quantity: float | None = None,
        allow_odd_lot: bool = False,
    ) -> ExecutionProposal:
        if not isinstance(order, Order):
            raise TypeError("order must be an Order")
        if not isinstance(policy, ExecutionPolicy):
            raise TypeError("policy must be an ExecutionPolicy")
        if not isfinite(fee_rate) or fee_rate < 0:
            raise ValueError("fee_rate must be nonnegative and finite")
        if not market.bar_present:
            return self._missing(policy, "missing_bar")
        raw_price = self._selected_price(order, market)
        if order.order_type == "stop" and raw_price is None:
            return ExecutionProposal("wait", reason="stop_not_triggered")
        if raw_price is None or not isfinite(raw_price) or raw_price <= 0:
            return self._missing(policy, "invalid_price")
        if market.volume is None:
            if policy.missing_volume == "block":
                return ExecutionProposal("wait", reason="missing_volume")
        elif market.volume <= 0 and policy.zero_volume == "block":
            return ExecutionProposal("wait", reason="zero_volume")

        quantity = requested_quantity if requested_quantity is not None else order.quantity
        if quantity is None and order.side == "sell":
            quantity = account.position_quantity * order.fraction
        if quantity is None or not isfinite(float(quantity)) or quantity < 0:
            return ExecutionProposal("reject", reason="invalid_quantity")
        quantity = float(quantity)
        cost: TradeCost = policy.cost

        if order.side == "sell":
            if account.position_quantity <= 0:
                return ExecutionProposal("reject", reason="no_position")
            if account.sellable_quantity <= 0:
                return ExecutionProposal("wait", reason="unsettled_shares")
            requested = quantity
            quantity = min(quantity, account.sellable_quantity, account.position_quantity)
            full_exit = quantity >= account.position_quantity - 1e-9 and allow_odd_lot
            if not full_exit:
                quantity = cost.round_lots(quantity)
            if quantity <= 0:
                return ExecutionProposal("reject", reason="zero_lot")
            fee = cost.fee_at_bps(raw_price * quantity, fee_rate)
            return ExecutionProposal(
                "fill", raw_price, quantity, fee, reason=None,
                remaining_quantity=max(0.0, requested - quantity),
            )

        quantity = cost.round_lots(quantity)
        if quantity <= 0:
            return ExecutionProposal("reject", reason="zero_lot")
        fee = cost.fee_at_bps(raw_price * quantity, fee_rate)
        if raw_price * quantity + fee > account.cash + 1e-7:
            if policy.insufficient_cash == "reject":
                return ExecutionProposal("reject", reason="insufficient_cash")
            quantity = cost.affordable_quantity(account.cash, raw_price, fee_rate)
            if quantity <= 0:
                return ExecutionProposal("reject", reason="insufficient_cash")
            fee = cost.fee_at_bps(raw_price * quantity, fee_rate)
            return ExecutionProposal(
                "fill", raw_price, quantity, fee, reason="cash_resized",
                remaining_quantity=max(0.0, float(requested_quantity or 0.0) - quantity),
            )
        return ExecutionProposal("fill", raw_price, quantity, fee)

    def _selected_price(self, order: Order, market: MarketView) -> float | None:
        if order.order_type != "stop":
            return market.price
        if market.phase != "intrabar" or market.low is None or market.open_price is None:
            return None
        if market.low > float(order.stop_price):
            return None
        return market.open_price if market.open_price <= float(order.stop_price) else float(order.stop_price)

    def _missing(self, policy: ExecutionPolicy, reason: str) -> ExecutionProposal:
        action = "reject" if policy.missing_bar == "reject" else "wait"
        return ExecutionProposal(action, reason=reason)


__all__ = ["MarketView", "AccountView", "ExecutionProposal", "DailyOhlcExactModel"]