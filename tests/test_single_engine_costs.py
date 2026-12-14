from __future__ import annotations

import inspect

import pandas as pd
import pytest

from app.backtest.engine import BacktestEngine
from app.market.scope import AssetRef, MarketScope

ASSET = "etf:510300.SH"


def _api():
    assert list(inspect.signature(BacktestEngine.run).parameters) == [
        "self", "strategy", "data", "scope", "initial_cash", "execution_policy", "progress"
    ]
    from app.backtest.costs import TradeCost
    from app.backtest.data import DataRequirements, EngineData
    from app.backtest.orders import ExecutionPolicy
    from app.backtest.strategy import DecisionStrategy
    return DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy


def _run(policy, DecisionStrategy, DataRequirements, EngineData, *, initial_cash=10_000.0):
    bars = pd.DataFrame([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
        {"trade_date": "20260105", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
    ])
    data = EngineData(bars={ASSET: bars}, series={}, features={}, selections={}, provenance={})
    scope = MarketScope(assets=[AssetRef.parse(ASSET)], start_date="20260102", end_date="20260105")

    class BuyThenClose(DecisionStrategy):
        key = "cost-case"
        label = "cost case"

        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0)

        def on_start(self, ctx):
            ctx.target_weights({ASSET: 0.5})

        def on_bar(self, ctx):
            if ctx.trade_date == "20260102":
                ctx.target_weights({})

    return BacktestEngine().run(BuyThenClose(), data, scope, initial_cash=initial_cash, execution_policy=policy)


def test_amv_static_point_eight_basis_point_fee_is_kept() -> None:
    _, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    policy = ExecutionPolicy(
        cost=TradeCost(
            commission_bps=0.8,
            min_commission=0,
            stamp_duty_bps=0,
            slippage_bps=0,
            lot_size=1,
            allow_fractional=True,
        )
    )
    result = _run(policy, DecisionStrategy, _api()[0], EngineData)

    assert [trade.side for trade in result.trades] == ["buy", "sell"]
    assert result.trades[0].fee == pytest.approx(result.trades[0].amount * 0.8 / 10_000)
    assert result.trades[1].fee == pytest.approx(result.trades[1].amount * 0.8 / 10_000)


def test_dated_fee_schedule_replaces_static_buy_and_sell_rates() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    policy = ExecutionPolicy(
        cost=TradeCost(
            commission_bps=0.8,
            min_commission=0,
            stamp_duty_bps=5,
            slippage_bps=0,
            lot_size=1,
            allow_fractional=True,
        ),
        fee_schedule=(("20260102", 2.0, 6.0), ("20260105", 10.0, 20.0)),
    )
    result = _run(policy, DecisionStrategy, DataRequirements, EngineData, initial_cash=100_000.0)

    buy, sell = result.trades
    assert buy.fee == pytest.approx(buy.amount * 2.0 / 10_000)
    assert sell.fee == pytest.approx(sell.amount * 20.0 / 10_000)
    assert result.payload["execution_policy"]["fee_schedule"] == [
        {"effective_date": "20260102", "buy_bps": 2.0, "sell_bps": 6.0},
        {"effective_date": "20260105", "buy_bps": 10.0, "sell_bps": 20.0},
    ]


def test_fixed_fee_is_charged_per_nonzero_fill_on_both_sides() -> None:
    _, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    policy = ExecutionPolicy(
        cost=TradeCost(
            commission_bps=0.8,
            fixed_fee=5,
            min_commission=0,
            stamp_duty_bps=0,
            slippage_bps=0,
            lot_size=1,
            allow_fractional=True,
        )
    )

    result = _run(policy, DecisionStrategy, _api()[0], EngineData)

    assert [trade.side for trade in result.trades] == ["buy", "sell"]
    for trade in result.trades:
        assert trade.fee == pytest.approx(5 + trade.amount * 0.8 / 10_000)


@pytest.mark.parametrize(
    ("amount", "rate", "expected"),
    [(10_000, 0.8, 5.8), (100_000, 0.8, 13.0), (0, 0.8, 0)],
)
def test_fixed_fee_formula_and_zero_amount(amount: float, rate: float, expected: float) -> None:
    from app.backtest.costs import TradeCost

    cost = TradeCost(commission_bps=rate, fixed_fee=5, min_commission=0)

    assert cost.fee_at_bps(amount, rate) == pytest.approx(expected)


def test_fixed_fee_is_included_in_affordable_integer_lot_calculation() -> None:
    from app.backtest.costs import TradeCost

    cost = TradeCost(
        commission_bps=0.8,
        fixed_fee=5,
        min_commission=0,
        stamp_duty_bps=0,
        lot_size=100,
        allow_fractional=False,
    )

    assert cost.affordable_quantity(1005.08, 10) == 100
    assert cost.affordable_quantity(1005.07, 10) == 0


def test_integer_lot_policy_rounds_buys_down_to_whole_lots() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    policy = ExecutionPolicy(
        cost=TradeCost(commission_bps=0, min_commission=0, stamp_duty_bps=0,
                       slippage_bps=0, lot_size=100, allow_fractional=False)
    )
    result = _run(policy, DecisionStrategy, DataRequirements, EngineData)

    buy = result.trades[0]
    assert buy.quantity % 100 == 0
    assert buy.amount <= 5_000.0


def test_first_day_cost_drawdown_matches_metric_without_synthetic_date_point() -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = pd.DataFrame([
        {"trade_date": "20260102", "open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0, "volume": 1000},
    ])
    policy = ExecutionPolicy(
        cost=TradeCost(commission_bps=0.8, min_commission=0, stamp_duty_bps=0,
                       slippage_bps=0, lot_size=1, allow_fractional=True)
    )

    class BuyOnStart(DecisionStrategy):
        key = "first-day-cost"
        label = "first day cost"

        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0)

        def on_start(self, ctx):
            ctx.target_weights({ASSET: 1.0})

        def on_bar(self, ctx):
            pass

    result = BacktestEngine().run(
        BuyOnStart(),
        EngineData(bars={ASSET: bars}, series={}, features={}, selections={}, provenance={}),
        MarketScope(assets=[AssetRef.parse(ASSET)], start_date="20260102", end_date="20260102"),
        initial_cash=1_000.0,
        execution_policy=policy,
    )

    assert len(result.equity_curve) == 1
    assert result.equity_curve[0].drawdown == pytest.approx(result.metrics.max_drawdown)
    assert result.metrics.max_drawdown < 0

@pytest.mark.parametrize("dated", [False, True])
@pytest.mark.parametrize(
    ("cash", "price", "minimum", "lot_size", "fractional", "expected"),
    [
        (1_000.0, 10.0, 0.0, 1, True, 1_000.0 / (10.0 * (1 + 0.8 / 10_000))),
        (10_000.0, 10.0, 5.0, 1, True, 999.5),
        (100_000_000.0, 1.0, 5.0, 100, False, 99_992_000.0),
    ],
)
def test_full_weight_buys_exact_maximum_with_static_or_dated_fees(
    dated, cash, price, minimum, lot_size, fractional, expected
) -> None:
    DataRequirements, EngineData, ExecutionPolicy, TradeCost, DecisionStrategy = _api()
    bars = pd.DataFrame([
        {"trade_date": "20260102", "open": price, "high": price, "low": price, "close": price, "volume": 1000},
    ])
    policy = ExecutionPolicy(
        cost=TradeCost(
            commission_bps=0.8 if not dated else 90.0,
            min_commission=minimum,
            stamp_duty_bps=0,
            slippage_bps=0,
            lot_size=lot_size,
            allow_fractional=fractional,
        ),
        fee_schedule=(("20260102", 0.8, 0.8),) if dated else (),
    )

    class FullWeight(DecisionStrategy):
        key = "full-weight-affordability"
        label = "full weight affordability"

        def requirements(self):
            return DataRequirements(assets=(ASSET,), warmup_bars=0)

        def on_start(self, ctx):
            ctx.target_weights({ASSET: 1.0})

        def on_bar(self, ctx):
            pass

    result = BacktestEngine().run(
        FullWeight(),
        EngineData(bars={ASSET: bars}, series={}, features={}, selections={}, provenance={}),
        MarketScope(assets=[AssetRef.parse(ASSET)], start_date="20260102", end_date="20260102"),
        initial_cash=cash,
        execution_policy=policy,
    )

    buy = result.trades[0]
    assert buy.quantity == pytest.approx(expected)
    assert buy.amount + buy.fee <= cash + 1e-7
    assert result.payload["account_snapshots"][-1]["cash"] < 1.0
