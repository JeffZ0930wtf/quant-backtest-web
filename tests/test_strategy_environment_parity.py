from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path

import pandas as pd
import pytest

from app.backtest.costs import TradeCost
from app.backtest.data import EngineData
from app.backtest.engine import BacktestEngine
from app.backtest.orders import BookSpec, ExecutionPolicy
from app.backtest.strategy import DecisionStrategy
from app.market.scope import AssetRef, AssetType, MarketScope


ROOT = Path(__file__).resolve().parents[1]
BEFORE = ROOT / "tests" / "fixtures" / "strategy_environment_before"
BEFORE_HASHES = {
    "0AMV_multidx.py": "ef161ce335ab443c9a469269ebcd2cc860782ae9b605b70d9948520163ea3a00",
    "b1-gate-v5.py": "2d4a3e48a342ae07054edb24a84641bdd19b29d4015176f05eb83755c2e41dc4",
}


def _load(path: Path, module_name: str):
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load strategy fixture: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _load_after(key: str):
    path = ROOT / "strategies" / f"{key}.py"
    module = _load(path, f"qbw_after_{key.replace('-', '_')}")
    return next(
        value for value in vars(module).values()
        if isinstance(value, type) and issubclass(value, DecisionStrategy) and value is not DecisionStrategy
    )


def _load_before(filename: str):
    path = BEFORE / filename
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert digest == BEFORE_HASHES[filename]
    module = _load(path, f"qbw_before_{filename.replace('-', '_').replace('.', '_')}")
    return next(
        value for value in vars(module).values()
        if isinstance(value, type) and issubclass(value, DecisionStrategy) and value is not DecisionStrategy
    )


class _BeforeStrategyAdapter(DecisionStrategy):
    """Test-only bridge that forwards decisions and declares books explicitly."""

    def __init__(self, legacy, books: tuple[BookSpec, ...]) -> None:
        super().__init__(legacy.params)
        self.key = legacy.key
        self.label = legacy.label
        self._legacy = legacy
        self._declared_books = books

    def requirements(self):
        return self._legacy.requirements()

    def books(self):
        return self._declared_books

    def on_start(self, ctx):
        return self._legacy.on_start(ctx)

    def on_open(self, ctx):
        return self._legacy.on_open(ctx)

    def on_close(self, ctx):
        return self._legacy.on_close(ctx)

    def on_bar(self, ctx):
        return self._legacy.on_bar(ctx)

    def on_order(self, ctx, order):
        return self._legacy.on_order(ctx, order)

    def on_fill(self, ctx, fill):
        return self._legacy.on_fill(ctx, fill)

    def on_finish(self, ctx):
        return self._legacy.on_finish(ctx)


def _policy(key: str, books: tuple[BookSpec, ...]) -> ExecutionPolicy:
    if key == "0AMV_multidx":
        return ExecutionPolicy(
            cost=TradeCost(
                commission_bps=0.8,
                min_commission=0.0,
                stamp_duty_bps=0.0,
                slippage_bps=0.0,
                lot_size=1,
                allow_fractional=True,
            ),
            books=books,
            settlement="T0",
            terminal="mark",
        )
    return ExecutionPolicy(
        cost=TradeCost(
            commission_bps=0.0,
            min_commission=0.0,
            stamp_duty_bps=0.0,
            slippage_bps=0.0,
            lot_size=100,
            allow_fractional=False,
        ),
        fee_schedule=(("20000101", 0.9, 10.9), ("20230828", 0.9, 5.9)),
        books=books,
        settlement="T1",
        terminal="mark",
    )


def _run(strategy, data: EngineData, assets: list[AssetRef], dates: list[str], policy: ExecutionPolicy):
    scope = MarketScope(assets=assets, start_date=dates[0], end_date=dates[-1])
    return BacktestEngine().run(
        strategy, data, scope, initial_cash=1_000_000.0, execution_policy=policy,
    )


def _observed_run(result) -> dict[str, object]:
    serialized = result.to_dict()
    return {
        "orders": result.payload["orders"],
        "trades": serialized["trades"],
        "open_positions": result.payload["open_positions"],
        "account_snapshots": result.payload["account_snapshots"],
        "equity_curve": serialized["equity_curve"],
        "metrics": serialized["metrics"],
        "execution_policy": result.payload["execution_policy"],
    }


def _assert_same_run(before, after) -> None:
    assert _observed_run(before) == _observed_run(after)


@pytest.mark.parametrize("rebalance", ["none", "daily"])
def test_0amv_before_after_match_with_explicit_fractional_environment(rebalance: str) -> None:
    key = "0AMV_multidx"
    assets = [
        AssetRef(asset_type=AssetType.INDEX, code="932000.CSI"),
        AssetRef(asset_type=AssetType.INDEX, code="000905.SH"),
        AssetRef(asset_type=AssetType.INDEX, code="000300.SH"),
    ]
    dates = pd.bdate_range("2024-01-02", periods=6).strftime("%Y%m%d").tolist()
    bars = {}
    for index, asset in enumerate(assets):
        close = [10.0, 10.0, 10.0, 11.0 if index == 0 else 10.0, 10.5 if index == 0 else 10.0, 10.0]
        bars[asset.key] = pd.DataFrame(
            {
                "trade_date": dates,
                "open": close,
                "high": [value + 0.1 for value in close],
                "low": [value - 0.1 for value in close],
                "close": close,
                "volume": [1_000_000.0] * len(dates),
            }
        )
    data = EngineData(
        bars=bars,
        series={"amv": pd.Series([100.0, 105.0, 105.0, 105.0, 105.0, 110.0], index=pd.to_datetime(dates))},
        features={},
        selections={},
        provenance={"fixture": "strategy environment parity: AMV signals, close peak and re-entry"},
    )
    params = {"rebalance": rebalance, "peak_stop": 0.03}
    after = _load_after(key)(params)
    books = after.books()
    before = _BeforeStrategyAdapter(_load_before("0AMV_multidx.py")(params), books)
    policy = _policy(key, books)

    assert not hasattr(before, "execution_policy")
    assert books == (
        (BookSpec("main", 1.0),)
        if rebalance == "daily"
        else (BookSpec("idx2000", 0.7), BookSpec("idx500", 0.2), BookSpec("idx300", 0.1))
    )
    _assert_same_run(_run(before, data, assets, dates, policy), _run(after, data, assets, dates, policy))


def test_b1_before_after_match_seeded_selection_stop_feedback_and_t1_policy() -> None:
    key = "b1-gate-v5"
    strategy_class = _load_after(key)
    before_class = _load_before("b1-gate-v5.py")
    assets = [AssetRef(asset_type=AssetType.STOCK, code=code) for code in ("000001.SZ", "000002.SZ", "000003.SZ")]
    dates = pd.bdate_range("2024-01-02", periods=8).strftime("%Y%m%d").tolist()
    close = [10.0, 10.0, 10.0, 8.8, 8.7, 8.7, 8.7, 8.7]
    bars = {
        asset.key: pd.DataFrame(
            {
                "trade_date": dates,
                "open": close,
                "high": [value + 0.1 for value in close],
                "low": [value - 0.1 for value in close],
                "close": close,
                "volume": [10_000.0] * len(dates),
            }
        )
        for asset in assets
    }
    selections = {
        "b1": pd.DataFrame(
            {
                "trade_date": [dates[1]] * 3,
                "code": [asset.code for asset in assets],
                "score": [30.0, 20.0, 10.0],
            }
        )
    }
    features = {
        "st_status": pd.DataFrame(
            {
                "trade_date": [dates[1]],
                "asset": [assets[0].key],
                "code": [assets[0].code],
                "is_st": [True],
            }
        )
    }
    data = EngineData(
        bars=bars,
        series={"amv": pd.Series([100.0, 105.0, *([105.0] * 6)], index=pd.to_datetime(dates))},
        features=features,
        selections=selections,
        provenance={"fixture": "strategy environment parity: ranking, ST filter and two-close stop"},
    )
    params = {
        "max_positions": 1,
        "shadow_exit": False,
        "white_trim": False,
        "readd_on_signal": False,
    }
    after = strategy_class(params)
    books = after.books()
    before = _BeforeStrategyAdapter(before_class(params), books)
    policy = _policy(key, books)

    assert books == (BookSpec("main", 1.0),)
    assert not hasattr(before, "execution_policy")
    before_result = _run(before, data, assets, dates, policy)
    after_result = _run(after, data, assets, dates, policy)
    _assert_same_run(before_result, after_result)

    orders = before_result.payload["orders"]
    assert any(order["reason"] == "b1_entry" and order["filled_quantity"] > 0 for order in orders)
    assert any(order["reason"] == "stop_loss" and order["filled_quantity"] > 0 for order in orders)
    assert before_result.payload["open_positions"] == []
