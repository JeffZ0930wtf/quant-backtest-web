from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TradeCost:
    """A-share style transaction cost model.

    Values are expressed in basis points (1 bp = 0.01%) so the numbers match how
    brokers quote them.  ``stamp_duty_bps`` applies to sells only.

    默认费率按「佣金万分之 0.8（最低 5 元）+ 印花税万分之 5（仅卖出）+ 滑点 2bp」
    配置；券商费率不同的话，构造 ``TradeCost(commission_bps=...)`` 覆盖即可。
    """

    commission_bps: float = 0.8
    min_commission: float = 5.0
    stamp_duty_bps: float = 5.0
    slippage_bps: float = 2.0
    lot_size: int = 100
    allow_fractional: bool = False
    # 当日卖出后当日不能再买（A 股 T+1），由引擎的状态机负责；这里只描述钱。

    # ---- 成交价 ----
    def buy_fill_price(self, price: float) -> float:
        return price * (1 + self.slippage_bps / 10_000.0)

    def sell_fill_price(self, price: float) -> float:
        return price * (1 - self.slippage_bps / 10_000.0)

    # ---- 费用 ----
    def buy_fee(self, amount: float) -> float:
        fee = abs(amount) * self.commission_bps / 10_000.0
        return max(fee, self.min_commission) if amount else 0.0

    def sell_fee(self, amount: float) -> float:
        fee = abs(amount) * (self.commission_bps + self.stamp_duty_bps) / 10_000.0
        return max(fee, self.min_commission) if amount else 0.0

    # ---- 数量 ----
    def affordable_quantity(self, cash: float, fill_price: float) -> float:
        """Maximum quantity buyable with ``cash`` at ``fill_price``, fees included."""
        if fill_price <= 0 or cash <= 0:
            return 0.0
        # 先按费率估算，再收敛一次，避免因为最低佣金而超买。
        rate = self.commission_bps / 10_000.0
        raw = cash / (fill_price * (1 + rate))
        if not self.allow_fractional:
            raw = (int(raw / self.lot_size)) * self.lot_size
        for _ in range(4):
            if raw <= 0:
                return 0.0
            amount = raw * fill_price
            total = amount + self.buy_fee(amount)
            if total <= cash:
                return raw
            if self.allow_fractional:
                raw = raw * 0.995
            else:
                raw = max(0.0, raw - self.lot_size)
        return 0.0

    def round_lots(self, quantity: float) -> float:
        if self.allow_fractional:
            return quantity
        return float((int(quantity / self.lot_size)) * self.lot_size)


DEFAULT_COST = TradeCost()
