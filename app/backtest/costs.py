from __future__ import annotations

from dataclasses import dataclass
from math import isfinite, nextafter


@dataclass(frozen=True)
class TradeCost:
    """Transaction cost assumptions shared by every engine fill."""

    commission_bps: float = 0.8
    min_commission: float = 5.0
    stamp_duty_bps: float = 5.0
    slippage_bps: float = 0.0
    lot_size: int = 100
    allow_fractional: bool = False
    fixed_fee: float = 0.0

    def __post_init__(self) -> None:
        values = (self.commission_bps, self.fixed_fee, self.min_commission, self.stamp_duty_bps, self.slippage_bps)
        if any(not isfinite(value) or value < 0 for value in values):
            raise ValueError("cost rates and fees must be nonnegative and finite")
        if isinstance(self.lot_size, bool) or not isinstance(self.lot_size, int) or self.lot_size <= 0:
            raise ValueError("lot_size must be positive")
        if not isinstance(self.allow_fractional, bool):
            raise ValueError("allow_fractional must be a boolean")

    def buy_fill_price(self, price: float) -> float:
        return price * (1 + self.slippage_bps / 10_000.0)

    def sell_fill_price(self, price: float) -> float:
        return price * (1 - self.slippage_bps / 10_000.0)

    def fee_at_bps(self, amount: float, rate_bps: float) -> float:
        if amount == 0:
            return 0.0
        return self.fixed_fee + max(abs(amount) * rate_bps / 10_000.0, self.min_commission)

    def buy_fee(self, amount: float) -> float:
        return self.fee_at_bps(amount, self.commission_bps)

    def sell_fee(self, amount: float) -> float:
        return self.fee_at_bps(amount, self.commission_bps + self.stamp_duty_bps)

    def affordable_quantity(self, cash: float, fill_price: float, rate_bps: float | None = None) -> float:
        """Return the largest lot-rounded quantity affordable after buy fees."""
        if fill_price <= 0 or cash <= 0:
            return 0.0
        rate = self.commission_bps if rate_bps is None else rate_bps
        rate_fraction = rate / 10_000.0
        amount_limit = min(
            (cash - self.fixed_fee) / (1.0 + rate_fraction),
            cash - self.fixed_fee - self.min_commission,
        )
        if amount_limit <= 0:
            return 0.0
        quantity = self.round_lots(amount_limit / fill_price)
        if quantity <= 0:
            return 0.0
        amount = quantity * fill_price
        if amount + self.fee_at_bps(amount, rate) > cash:
            quantity = nextafter(quantity, 0.0) if self.allow_fractional else max(0.0, quantity - self.lot_size)
            amount = quantity * fill_price
        if quantity <= 0 or amount + self.fee_at_bps(amount, rate) > cash:
            return 0.0
        return quantity

    def round_lots(self, quantity: float) -> float:
        if self.allow_fractional:
            return max(0.0, float(quantity))
        return float(max(0, int(quantity / self.lot_size)) * self.lot_size)


DEFAULT_COST = TradeCost()

__all__ = ["TradeCost", "DEFAULT_COST"]
