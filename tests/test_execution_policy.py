from __future__ import annotations

from dataclasses import FrozenInstanceError, fields
from datetime import datetime, timezone
from typing import get_args

import pytest

import app.backtest.data as data_models
import app.backtest.orders as order_models
from app.backtest.costs import DEFAULT_COST, TradeCost
from app.backtest.orders import BookSpec, ExecutionPolicy


def _require(module, name):
    assert hasattr(module, name), f"public contract is missing {module.__name__}.{name}"
    return getattr(module, name)


def _policy() -> ExecutionPolicy:
    expected_fields = {
        "model_id", "model_version", "insufficient_cash", "settlement",
        "missing_bar", "zero_volume", "missing_volume",
    }
    actual_fields = {item.name for item in fields(ExecutionPolicy)}
    assert expected_fields <= actual_fields, f"ExecutionPolicy is missing {expected_fields - actual_fields}"
    return ExecutionPolicy(
        cost=TradeCost(
            commission_bps=0.8,
            min_commission=5.0,
            stamp_duty_bps=5.0,
            slippage_bps=0,
            lot_size=100,
            allow_fractional=False,
        ),
        fee_schedule=(("20260102", 1.1, 5.8),),
        books=(BookSpec("main", 0.7), BookSpec("reserve", 0.3)),
        model_id="daily_ohlc_exact",
        model_version=1,
        insufficient_cash="reject",
        settlement="T1",
        missing_bar="reject",
        zero_volume="ignore",
        missing_volume="block",
        terminal="liquidate",
    )


def test_default_cost_uses_zero_slippage_for_exact_daily_model() -> None:
    assert DEFAULT_COST.slippage_bps == 0


def test_execution_policy_serialization_roundtrips_every_policy_field() -> None:
    serialize = _require(order_models, "serialize_execution_policy")
    deserialize = _require(order_models, "deserialize_execution_policy")
    policy = _policy()

    serialized = serialize(policy)
    restored = deserialize(serialized)

    assert serialized["schema_version"] == 2
    assert serialized["model_id"] == "daily_ohlc_exact"
    assert serialized["model_version"] == 1
    assert serialized["sdk_defaults"] == {"timing": "next_open", "tif": "GTC", "on_bar": "close"}
    assert set(serialized["cost"]) == {
        "commission_bps", "fixed_fee", "min_commission", "stamp_duty_bps", "slippage_bps", "lot_size", "allow_fractional",
    }
    assert serialized["fee_schedule"] == [
        {"effective_date": "20260102", "buy_bps": 1.1, "sell_bps": 5.8}
    ]
    assert serialized["books"] == [
        {"book_id": "main", "weight": 0.7}, {"book_id": "reserve", "weight": 0.3}
    ]
    assert restored == policy


def test_schema_v2_without_only_fixed_fee_restores_with_fixed_fee_zero() -> None:
    serialize = _require(order_models, "serialize_execution_policy")
    deserialize = _require(order_models, "deserialize_execution_policy")
    legacy = serialize(_policy())
    legacy["cost"].pop("fixed_fee")

    restored = deserialize(legacy)

    assert restored.cost.fixed_fee == 0
    assert restored.cost.min_commission == 5
    assert serialize(restored)["cost"]["fixed_fee"] == 0

    missing_another_field = serialize(_policy())
    missing_another_field["cost"].pop("min_commission")
    with pytest.raises(ValueError, match="cost fields do not match"):
        deserialize(missing_another_field)


def test_policy_serialization_includes_fixed_assumptions_and_defaults() -> None:
    serialize = _require(order_models, "serialize_execution_policy")
    serialized = serialize(ExecutionPolicy(cost=TradeCost(commission_bps=0, min_commission=0, stamp_duty_bps=0, slippage_bps=0, lot_size=100)))

    assert serialized["sdk_defaults"] == {"timing": "next_open", "tif": "GTC", "on_bar": "close"}
    assert serialized["assumptions"] == {
        "execution_frequency": "daily",
        "intraday_execution_supported": False,
        "same_bar_execution": "daily phase approximation",
        "volume": "whole-session daily volume proxy",
        "stop_rule": "gap open or trigger on low breach",
        "price_slippage": "none",
    }


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("model_id", "other", "unknown execution model"),
        ("model_version", 2, "unsupported execution model version"),
        ("schema_version", 1, "schema_version"),
        ("unexpected", True, "unknown execution policy field"),
    ],
)
def test_deserializer_rejects_unknown_or_unsupported_policy_contract(field, value, message) -> None:
    serialize = _require(order_models, "serialize_execution_policy")
    deserialize = _require(order_models, "deserialize_execution_policy")
    serialized = serialize(ExecutionPolicy(cost=TradeCost(commission_bps=0, min_commission=0, stamp_duty_bps=0, slippage_bps=0, lot_size=100)))
    serialized[field] = value

    with pytest.raises((TypeError, ValueError), match=message):
        deserialize(serialized)


def test_exact_daily_model_rejects_nonzero_price_slippage() -> None:
    with pytest.raises(ValueError, match="slippage_bps=0"):
        ExecutionPolicy(cost=TradeCost(slippage_bps=1))


def test_order_rejects_unknown_timing_and_time_in_force() -> None:
    actual_fields = {item.name for item in fields(order_models.Order)}
    assert {"timing", "tif"} <= actual_fields
    with pytest.raises(ValueError, match="timing"):
        order_models.Order(asset="etf:510300.SH", side="buy", timing="after_close")
    with pytest.raises(ValueError, match="tif"):
        order_models.Order(asset="etf:510300.SH", side="buy", tif="IOC")


def test_public_literal_types_list_only_supported_values() -> None:
    execution_timing = _require(order_models, "ExecutionTiming")
    time_in_force = _require(order_models, "TimeInForce")
    order_status = _require(order_models, "OrderStatus")
    market_phase = _require(order_models, "MarketPhase")

    assert get_args(execution_timing) == ("same_open", "same_close", "next_open", "next_close")
    assert get_args(time_in_force) == ("DAY", "GTC")
    assert get_args(order_status) == (
        "submitted", "accepted", "partially_filled", "filled", "canceled", "rejected", "expired"
    )
    assert get_args(market_phase) == ("start", "open", "intrabar", "close", "finish")


def test_event_time_requires_timezone_aware_observed_timestamps() -> None:
    event_time = _require(data_models, "EventTime")
    event = event_time("20260102", "open", 4, datetime(2026, 1, 2, 1, 30, tzinfo=timezone.utc))
    assert event.timestamp is not None and event.timestamp.utcoffset() is not None
    with pytest.raises(ValueError, match="timezone-aware"):
        event_time("20260102", "open", 4, datetime(2026, 1, 2, 9, 30))


def test_order_view_copies_and_freezes_target_weights() -> None:
    order_view = _require(order_models, "OrderView")
    event_time = _require(data_models, "EventTime")
    weights = {"etf:510300.SH": 0.5}
    timestamp = event_time("20260102", "close", 1)
    view = order_view(
        order_id="run-000001", parent_order_id=None, asset=None, book_id="main", side="buy",
        order_type="target", status="accepted", timing="same_close", tif="DAY",
        requested_quantity=None, filled_quantity=0.0, remaining_quantity=None, reason="rebalance",
        status_reason=None, submitted_at=timestamp, updated_at=timestamp, weights=weights,
    )
    weights["etf:510300.SH"] = 1.0
    assert view.weights == {"etf:510300.SH": 0.5}
    with pytest.raises(TypeError):
        view.weights["etf:510300.SH"] = 0.8
    with pytest.raises(FrozenInstanceError):
        view.status = "filled"


def test_fill_view_adds_order_parent_and_event_time_fields() -> None:
    event_time = _require(data_models, "EventTime")
    expected = {"order_id", "parent_order_id", "event_time"}
    actual = {item.name for item in fields(order_models.FillView)}
    assert expected <= actual
    event = event_time("20260102", "open", 8)
    fill = order_models.FillView(
        asset="etf:510300.SH", book_id="main", side="buy", trade_date="20260102",
        price=10.0, quantity=100.0, fee=5.0, reason="signal", position_after=100.0,
        order_id="run-000003", parent_order_id="run-000001", event_time=event,
    )
    assert (fill.order_id, fill.parent_order_id, fill.event_time) == ("run-000003", "run-000001", event)

def test_daily_exact_execution_model_proposes_fill_without_account_mutation() -> None:
    import importlib.util
    from app.backtest.costs import TradeCost
    from app.backtest.orders import ExecutionPolicy, Order

    assert importlib.util.find_spec("app.backtest.execution_model") is not None, "pure execution model module is missing"
    from app.backtest.execution_model import AccountView, DailyOhlcExactModel, MarketView

    order = Order("etf:510300.SH", "buy", quantity=100)
    policy = ExecutionPolicy(cost=TradeCost(commission_bps=0, min_commission=0, stamp_duty_bps=0, slippage_bps=0, lot_size=100))
    account = AccountView(cash=2_000.0, position_quantity=0.0, sellable_quantity=0.0)
    before = account
    market = MarketView(phase="open", trade_date="20260102", bar_present=True, price=10.0, open_price=10.0, high=99.0, low=1.0, volume=1000.0)

    proposal = DailyOhlcExactModel().evaluate(order, market, account, policy, fee_rate=0.0)

    assert proposal.action == "fill"
    assert proposal.price == 10.0
    assert proposal.quantity == 100.0
    assert proposal.fee == 0.0
    assert account is before and account.cash == 2_000.0 and account.position_quantity == 0.0
