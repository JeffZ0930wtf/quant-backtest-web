"""Acceptance tests for the ported 0AMV strategy (CONTRACT §7 golden numbers)."""

from __future__ import annotations

import math

import pandas as pd
import pytest

from app.market.scope import AssetRef, MarketScope
from app.strategy.amv import (
    DEFAULT_PRICE_CODE,
    AmvStrategy,
    load_amv_series,
    load_price_frame,
    run_amv_backtest,
    summarize_run,
)
from app.strategy.base import StrategyContext
from app.strategy.registry import get_strategy, list_strategies
from app.strategy.sweep import DEFAULT_GRID, run_sweep, write_sweep_csv

GOLDEN_TOTAL_RETURN = 3.439
GOLDEN_CAGR = 0.1660
GOLDEN_MAX_DRAWDOWN = -0.1483
GOLDEN_TRADES = 75
GOLDEN_WIN_RATE = 0.52


@pytest.fixture(scope="module")
def market() -> tuple[pd.DataFrame, pd.Series]:
    return load_price_frame(DEFAULT_PRICE_CODE), load_amv_series()


@pytest.fixture(scope="module")
def golden(market: tuple[pd.DataFrame, pd.Series]) -> tuple[pd.Series, pd.Series, pd.DataFrame]:
    px, amv = market
    return run_amv_backtest(px, amv)


def test_golden_trade_count(golden: tuple[pd.Series, pd.Series, pd.DataFrame]) -> None:
    _, _, trades = golden
    assert len(trades) == GOLDEN_TRADES


def test_golden_metrics(golden: tuple[pd.Series, pd.Series, pd.DataFrame]) -> None:
    nav, held, trades = golden
    metrics = summarize_run(nav, held, trades)

    assert metrics["trade_count"] == GOLDEN_TRADES
    assert abs(metrics["total_return"] - GOLDEN_TOTAL_RETURN) <= 0.01
    # CONTRACT §7: CAGR tolerance ±0.35pp (adjust-mode differences).
    assert abs(metrics["cagr"] - GOLDEN_CAGR) <= 0.0035
    assert abs(metrics["max_drawdown"] - GOLDEN_MAX_DRAWDOWN) <= 0.003
    assert abs(metrics["win_rate"] - GOLDEN_WIN_RATE) <= 0.02
    assert metrics["max_drawdown"] < 0


def test_nav_matches_reference_final_value(golden: tuple[pd.Series, pd.Series, pd.DataFrame]) -> None:
    nav, _, _ = golden
    assert len(nav) == 2445
    assert nav.iloc[0] == pytest.approx(1.0)
    # Exact port of amv_bt/backtest2.py: final unit NAV 4.438551...
    assert nav.iloc[-1] == pytest.approx(4.438551, abs=1e-5)
    assert nav.to_numpy().min() > 0


def _context_from_csv(px: pd.DataFrame) -> StrategyContext:
    frame = px.reset_index().rename(columns={"date": "trade_date"})
    frame["trade_date"] = pd.to_datetime(frame["trade_date"]).dt.strftime("%Y%m%d")
    columns = ["trade_date", "open", "high", "low", "close"]
    scope = MarketScope(
        assets=[AssetRef(asset_type="stock", code="512100.SH")],
        start_date="20161104",
        end_date="20261130",
        adjust="qfq",
    )
    return StrategyContext(
        scope=scope,
        market_data={"stock:512100.SH": frame[columns].copy()},
    )


def test_strategy_builds_contract_result(market: tuple[pd.DataFrame, pd.Series]) -> None:
    px, _ = market
    result = AmvStrategy().run(_context_from_csv(px))
    payload = result.to_dict()

    assert result.strategy_name == "amv-0amv"
    assert len(result.equity_curve) == len(px) == 2445
    assert payload["equity_curve"][0]["drawdown"] == pytest.approx(0.0)
    assert result.metrics.trade_count == GOLDEN_TRADES
    assert result.metrics.final_value == pytest.approx(4_438_551.13, rel=1e-6)

    # one buy + one sell record per round trip
    assert len(result.trades) == 2 * GOLDEN_TRADES
    reasons = {trade.reason for trade in result.trades}
    assert reasons <= {"signal", "peak_stop", "ma_break", "amv_stop", "eod"}
    assert {"signal", "peak_stop", "ma_break"} <= reasons
    assert all(trade.fee >= 0 for trade in result.trades)
    assert all(trade.quantity > 0 for trade in result.trades)
    sells = [trade for trade in result.trades if trade.side == "sell"]
    assert len(sells) == GOLDEN_TRADES
    assert all(trade.pnl is not None for trade in sells)

    contract_fields = {
        "initial_value",
        "final_value",
        "total_return",
        "cagr",
        "max_drawdown",
        "volatility",
        "sharpe",
        "sortino",
        "calmar",
        "exposure",
        "turnover",
        "trade_count",
        "win_rate",
        "avg_trade_return",
        "profit_factor",
    }
    assert contract_fields <= set(payload["metrics"])
    assert payload["metrics"]["max_drawdown"] < 0
    assert payload["equity_curve"][-1]["value"] == pytest.approx(result.metrics.final_value)


def test_registry_exposes_amv_strategy() -> None:
    spec = get_strategy("amv-0amv")
    assert spec.name == "amv-0amv"
    assert isinstance(spec.strategy, AmvStrategy)

    catalog = {item["name"]: item for item in list_strategies()}
    assert "amv-0amv" in catalog
    params = catalog["amv-0amv"]["parameters"]
    assert params["entry_threshold"] == 4.0
    assert params["peak_stop"] == 0.04
    assert params["ma_window"] == 10
    assert params["amv_stop"] == -2.3
    assert params["cost_bps"] == 2.0
    assert "amv_path" in params and "calendar_path" in params

    tuned = get_strategy("amv-0amv", {"peak_stop": 0.05, "ma_window": 13})
    assert isinstance(tuned.strategy, AmvStrategy)
    assert tuned.strategy.peak_stop == 0.05
    assert tuned.strategy.ma_window == 13


def test_sweep_produces_full_grid(market: tuple[pd.DataFrame, pd.Series]) -> None:
    px, amv = market
    frame = run_sweep(px, amv)
    expected_rows = len(DEFAULT_GRID["peak_stop"]) * len(DEFAULT_GRID["ma_window"])
    assert expected_rows == 12
    assert len(frame) == 12
    assert set(frame["peak_stop"]) == set(DEFAULT_GRID["peak_stop"])
    assert set(frame["ma_window"]) == set(DEFAULT_GRID["ma_window"])
    assert len(frame.drop_duplicates(["peak_stop", "ma_window"])) == 12
    assert frame["trade_count"].gt(0).all()

    target = write_sweep_csv(frame, path="results/sweep_amv.csv")
    assert target.exists()
    written = pd.read_csv(target)
    assert len(written) == 12
    assert written["cagr"].map(math.isfinite).all()
