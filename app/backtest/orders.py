"""Order, execution-policy, and immutable lifecycle view declarations."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from math import isfinite
from types import MappingProxyType
from typing import Any, Literal, Mapping

from app.backtest.costs import TradeCost
from app.backtest.data import EventTime

ExecutionTiming = Literal["same_open", "same_close", "next_open", "next_close"]
TimeInForce = Literal["DAY", "GTC"]
OrderStatus = Literal[
    "submitted", "accepted", "partially_filled", "filled", "canceled", "rejected", "expired"
]
MarketPhase = Literal["start", "open", "intrabar", "close", "finish"]
OrderSide = Literal["buy", "sell"]
OrderType = Literal["market", "stop", "target"]

_EXECUTION_TIMINGS = {"same_open", "same_close", "next_open", "next_close"}
_TIME_IN_FORCE = {"DAY", "GTC"}
_ORDER_STATUSES = {"submitted", "accepted", "partially_filled", "filled", "canceled", "rejected", "expired"}

SDK_DEFAULTS = {"timing": "next_open", "tif": "GTC", "on_bar": "close"}
EXECUTION_ASSUMPTIONS = {
    "execution_frequency": "daily",
    "intraday_execution_supported": False,
    "same_bar_execution": "daily phase approximation",
    "volume": "whole-session daily volume proxy",
    "stop_rule": "gap open or trigger on low breach",
    "price_slippage": "none",
}


@dataclass(frozen=True)
class BookSpec:
    book_id: str = "main"
    weight: float = 1.0

    def __post_init__(self) -> None:
        if not isinstance(self.book_id, str) or not self.book_id.strip():
            raise ValueError("book_id must not be empty")
        if not isfinite(self.weight) or self.weight <= 0:
            raise ValueError("book weight must be positive and finite")


@dataclass(frozen=True)
class ExecutionPolicy:
    cost: TradeCost
    fee_schedule: tuple[tuple[str, float, float], ...] = ()
    books: tuple[BookSpec, ...] = (BookSpec(),)
    model_id: str = "daily_ohlc_exact"
    model_version: int = 1
    insufficient_cash: Literal["resize", "reject"] = "resize"
    settlement: Literal["T0", "T1"] = "T0"
    missing_bar: Literal["wait", "reject"] = "wait"
    zero_volume: Literal["block", "ignore"] = "block"
    missing_volume: Literal["allow", "block"] = "allow"
    terminal: Literal["mark", "liquidate"] = "mark"

    def __post_init__(self) -> None:
        if not isinstance(self.cost, TradeCost):
            raise TypeError("execution policy cost must be a TradeCost")
        if self.model_id != "daily_ohlc_exact":
            raise ValueError(f"unknown execution model: {self.model_id}")
        if isinstance(self.model_version, bool) or self.model_version != 1:
            raise ValueError(f"unsupported execution model version: {self.model_version}")
        if self.cost.slippage_bps != 0:
            raise ValueError(
                "daily_ohlc_exact requires cost.slippage_bps=0; model price movement is represented by market phase prices"
            )
        if self.insufficient_cash not in {"resize", "reject"}:
            raise ValueError("insufficient_cash must be 'resize' or 'reject'")
        if self.settlement not in {"T0", "T1"}:
            raise ValueError("settlement must be 'T0' or 'T1'")
        if self.missing_bar not in {"wait", "reject"}:
            raise ValueError("missing_bar must be 'wait' or 'reject'")
        if self.zero_volume not in {"block", "ignore"}:
            raise ValueError("zero_volume must be 'block' or 'ignore'")
        if self.missing_volume not in {"allow", "block"}:
            raise ValueError("missing_volume must be 'allow' or 'block'")
        if self.terminal not in {"mark", "liquidate"}:
            raise ValueError("terminal must be 'mark' or 'liquidate'")
        if not self.books:
            raise ValueError("execution policy requires at least one book")
        if any(not isinstance(book, BookSpec) for book in self.books):
            raise TypeError("execution policy books must be BookSpec values")
        object.__setattr__(self, "books", tuple(self.books))
        ids = [book.book_id for book in self.books]
        if len(set(ids)) != len(ids):
            raise ValueError("book_id values must be unique")
        if sum(book.weight for book in self.books) > 1.0 + 1e-12:
            raise ValueError("book weights must sum to at most 1")
        normalized_schedule = tuple(tuple(entry) for entry in self.fee_schedule)
        object.__setattr__(self, "fee_schedule", normalized_schedule)
        previous = ""
        for entry in normalized_schedule:
            if len(entry) != 3:
                raise ValueError("fee schedule entries must be (effective_date, buy_bps, sell_bps)")
            effective_date, buy_bps, sell_bps = entry
            try:
                datetime.strptime(effective_date, "%Y%m%d")
            except (TypeError, ValueError) as exc:
                raise ValueError("fee schedule dates must use YYYYMMDD") from exc
            if effective_date <= previous:
                raise ValueError("fee schedule dates must be unique and ascending")
            if not isfinite(buy_bps) or not isfinite(sell_bps) or buy_bps < 0 or sell_bps < 0:
                raise ValueError("fee rates must be nonnegative and finite")
            previous = effective_date


@dataclass(frozen=True)
class Order:
    asset: str
    side: Literal["buy", "sell"]
    book_id: str = "main"
    weight: float | None = None
    quantity: float | None = None
    fraction: float = 1.0
    reason: str = "signal"
    timing: ExecutionTiming = "next_open"
    tif: TimeInForce = "GTC"
    order_type: OrderType = "market"
    stop_price: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.asset, str) or not self.asset.strip():
            raise ValueError("order asset must not be empty")
        if self.side not in {"buy", "sell"}:
            raise ValueError("order side must be 'buy' or 'sell'")
        if not isinstance(self.book_id, str) or not self.book_id.strip():
            raise ValueError("order book_id must not be empty")
        if self.timing not in _EXECUTION_TIMINGS:
            raise ValueError(f"invalid order timing: {self.timing}")
        if self.tif not in _TIME_IN_FORCE:
            raise ValueError(f"invalid order tif: {self.tif}")
        if self.order_type not in {"market", "stop", "target"}:
            raise ValueError(f"invalid order type: {self.order_type}")
        if self.order_type == "stop":
            if self.side != "sell" or self.stop_price is None or not isfinite(self.stop_price) or self.stop_price <= 0:
                raise ValueError("sell stop requires a positive finite stop_price")
        elif self.stop_price is not None:
            raise ValueError("stop_price is only valid for stop orders")
        if self.weight is not None and (not isfinite(self.weight) or self.weight < 0):
            raise ValueError("order weight must be nonnegative and finite")
        if self.quantity is not None and (not isfinite(self.quantity) or self.quantity < 0):
            raise ValueError("order quantity must be nonnegative and finite")
        if not isfinite(self.fraction) or not 0 <= self.fraction <= 1:
            raise ValueError("order fraction must be between zero and one")


@dataclass(frozen=True)
class OrderView:
    order_id: str
    parent_order_id: str | None
    asset: str | None
    book_id: str
    side: Literal["buy", "sell"]
    order_type: Literal["market", "stop", "target"]
    status: OrderStatus
    timing: ExecutionTiming
    tif: TimeInForce
    requested_quantity: float | None
    filled_quantity: float
    remaining_quantity: float | None
    reason: str
    status_reason: str | None
    submitted_at: EventTime
    updated_at: EventTime
    weights: Mapping[str, float] | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not self.order_id:
            raise ValueError("order_id must not be empty")
        if self.timing not in _EXECUTION_TIMINGS:
            raise ValueError(f"invalid order timing: {self.timing}")
        if self.tif not in _TIME_IN_FORCE:
            raise ValueError(f"invalid order tif: {self.tif}")
        if self.order_type not in {"market", "stop", "target"}:
            raise ValueError(f"invalid order type: {self.order_type}")
        if self.status not in _ORDER_STATUSES:
            raise ValueError(f"invalid order status: {self.status}")
        if self.weights is not None:
            copied = {str(asset): float(weight) for asset, weight in self.weights.items()}
            if any(not isfinite(weight) or weight < 0 for weight in copied.values()):
                raise ValueError("target weights must be nonnegative and finite")
            object.__setattr__(self, "weights", MappingProxyType(copied))


@dataclass(frozen=True)
class FillView:
    asset: str
    book_id: str
    side: Literal["buy", "sell"]
    trade_date: str
    price: float
    quantity: float
    fee: float
    reason: str
    position_after: float
    order_id: str | None = None
    parent_order_id: str | None = None
    event_time: EventTime | None = None


def serialize_execution_policy(policy: ExecutionPolicy) -> dict[str, Any]:
    """Return the one canonical, JSON-compatible representation of a run policy."""
    if not isinstance(policy, ExecutionPolicy):
        raise TypeError("policy must be an ExecutionPolicy")
    return {
        "schema_version": 2,
        "model_id": policy.model_id,
        "model_version": policy.model_version,
        "cost": {
            "commission_bps": policy.cost.commission_bps,
            "fixed_fee": policy.cost.fixed_fee,
            "min_commission": policy.cost.min_commission,
            "stamp_duty_bps": policy.cost.stamp_duty_bps,
            "slippage_bps": policy.cost.slippage_bps,
            "lot_size": policy.cost.lot_size,
            "allow_fractional": policy.cost.allow_fractional,
        },
        "fee_schedule": [
            {"effective_date": date, "buy_bps": buy_bps, "sell_bps": sell_bps}
            for date, buy_bps, sell_bps in policy.fee_schedule
        ],
        "books": [{"book_id": book.book_id, "weight": book.weight} for book in policy.books],
        "terminal": policy.terminal,
        "insufficient_cash": policy.insufficient_cash,
        "settlement": policy.settlement,
        "missing_bar": policy.missing_bar,
        "zero_volume": policy.zero_volume,
        "missing_volume": policy.missing_volume,
        "sdk_defaults": dict(SDK_DEFAULTS),
        "assumptions": dict(EXECUTION_ASSUMPTIONS),
    }


def deserialize_execution_policy(data: Mapping[str, Any]) -> ExecutionPolicy:
    """Parse schema-v2 policies strictly, rejecting changed or unknown semantics."""
    if not isinstance(data, Mapping):
        raise TypeError("execution policy data must be a mapping")
    required = {
        "schema_version", "model_id", "model_version", "cost", "fee_schedule", "books",
        "terminal", "insufficient_cash", "settlement", "missing_bar", "zero_volume",
        "missing_volume", "sdk_defaults", "assumptions",
    }
    unknown = set(data) - required
    missing = required - set(data)
    if unknown:
        raise ValueError(f"unknown execution policy field: {', '.join(sorted(map(str, unknown)))}")
    if missing:
        raise ValueError(f"missing execution policy field: {', '.join(sorted(missing))}")
    if data["schema_version"] != 2:
        raise ValueError(f"unsupported execution policy schema_version: {data['schema_version']}")
    if data["model_id"] != "daily_ohlc_exact":
        raise ValueError(f"unknown execution model: {data['model_id']}")
    if isinstance(data["model_version"], bool) or data["model_version"] != 1:
        raise ValueError(f"unsupported execution model version: {data['model_version']}")
    if data["sdk_defaults"] != SDK_DEFAULTS:
        raise ValueError("execution policy sdk_defaults do not match this SDK contract")
    if data["assumptions"] != EXECUTION_ASSUMPTIONS:
        raise ValueError("execution policy assumptions do not match this model contract")

    cost_data = data["cost"]
    if not isinstance(cost_data, Mapping):
        raise TypeError("execution policy cost must be a mapping")
    cost_fields = {
        "commission_bps", "fixed_fee", "min_commission", "stamp_duty_bps", "slippage_bps", "lot_size", "allow_fractional"
    }
    if set(cost_data) == cost_fields - {"fixed_fee"}:
        cost_data = {**cost_data, "fixed_fee": 0.0}
    elif set(cost_data) != cost_fields:
        raise ValueError("execution policy cost fields do not match the schema")
    cost = TradeCost(**dict(cost_data))

    schedule_data = data["fee_schedule"]
    if not isinstance(schedule_data, (list, tuple)):
        raise TypeError("execution policy fee_schedule must be a sequence")
    fee_schedule: list[tuple[str, float, float]] = []
    for entry in schedule_data:
        if not isinstance(entry, Mapping) or set(entry) != {"effective_date", "buy_bps", "sell_bps"}:
            raise ValueError("execution policy fee schedule entry fields do not match the schema")
        fee_schedule.append((entry["effective_date"], entry["buy_bps"], entry["sell_bps"]))

    books_data = data["books"]
    if not isinstance(books_data, (list, tuple)):
        raise TypeError("execution policy books must be a sequence")
    books: list[BookSpec] = []
    for entry in books_data:
        if not isinstance(entry, Mapping) or set(entry) != {"book_id", "weight"}:
            raise ValueError("execution policy book fields do not match the schema")
        books.append(BookSpec(book_id=entry["book_id"], weight=entry["weight"]))

    return ExecutionPolicy(
        cost=cost,
        fee_schedule=tuple(fee_schedule),
        books=tuple(books),
        model_id=data["model_id"],
        model_version=data["model_version"],
        terminal=data["terminal"],
        insufficient_cash=data["insufficient_cash"],
        settlement=data["settlement"],
        missing_bar=data["missing_bar"],
        zero_volume=data["zero_volume"],
        missing_volume=data["missing_volume"],
    )


__all__ = [
    "BookSpec", "ExecutionPolicy", "Order", "OrderView", "FillView", "ExecutionTiming",
    "TimeInForce", "OrderStatus", "MarketPhase", "OrderSide", "OrderType",
    "serialize_execution_policy", "deserialize_execution_policy", "SDK_DEFAULTS", "EXECUTION_ASSUMPTIONS",
]
