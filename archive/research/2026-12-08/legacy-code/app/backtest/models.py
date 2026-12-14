from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

import pandas as pd

from app.market.scope import AssetRef, MarketScope


class Signal(str, Enum):
    BUY = "buy"
    SELL = "sell"
    HOLD = "hold"


@dataclass(frozen=True)
class BacktestContext:
    scope: MarketScope
    asset: AssetRef
    history: pd.DataFrame
    execution_date: str
    position_quantity: float


@dataclass(frozen=True)
class IgnoredSignal:
    trade_date: str
    asset: AssetRef
    signal: Signal
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "trade_date": self.trade_date,
            "asset": self.asset.model_dump(mode="json"),
            "signal": self.signal.value,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class BacktestWarning:
    code: str
    message: str
    start_date: str
    end_date: str

    def to_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "message": self.message,
            "start_date": self.start_date,
            "end_date": self.end_date,
        }
