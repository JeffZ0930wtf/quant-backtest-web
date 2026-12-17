from __future__ import annotations

import importlib.util
import random
from pathlib import Path

import pandas as pd
import pytest

from app.backtest.data import EngineData
from app.backtest.engine import BacktestEngine
from app.backtest.account import PositionView
from app.backtest.costs import TradeCost
from app.backtest.orders import ExecutionPolicy, FillView
from app.backtest.strategy import EventTime
from app.market.scope import AssetRef, AssetType, MarketScope


_STRATEGY_PATH = Path(__file__).resolve().parents[1] / "strategies" / "0AMV_multidx.py"


def _strategy_class():
    spec = importlib.util.spec_from_file_location("qbw_migrated_amv_portfolio", _STRATEGY_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load active AMV strategy source: {_STRATEGY_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.AmvV5PortfolioDecisionStrategy


def _assets() -> list[AssetRef]:
    return [
        AssetRef(asset_type=AssetType.INDEX, code="932000.CSI"),
        AssetRef(asset_type=AssetType.INDEX, code="000905.SH"),
        AssetRef(asset_type=AssetType.INDEX, code="000300.SH"),
    ]


def _engine_data(assets: list[AssetRef], dates: list[str], prices: dict[str, dict[str, list[float]]], amv: list[float]) -> EngineData:
    bars = {}
    for asset in assets:
        values = prices[asset.key]
        bars[asset.key] = pd.DataFrame(
            {
                "trade_date": dates,
                "open": values["open"],
                "high": values["high"],
                "low": values["low"],
                "close": values["close"],
                "volume": [1_000_000.0] * len(dates),
            }
        )
    return EngineData(
        bars=bars,
        series={"amv": pd.Series(amv, index=pd.to_datetime(dates), name="amv")},
        features={},
        selections={},
        provenance={"fixture": "amv intent"},
    )


def _run(strategy, assets: list[AssetRef], dates: list[str], data: EngineData):
    scope = MarketScope(assets=assets, start_date=dates[0], end_date=dates[-1])
    return BacktestEngine().run(
        strategy, data, scope, initial_cash=1_000_000.0,
        execution_policy=_amv_policy(strategy),
    )


def _amv_policy(strategy, *, commission_bps: float = 0.8) -> ExecutionPolicy:
    """Explicit historical AMV environment used by decision regression fixtures."""
    return ExecutionPolicy(
        cost=TradeCost(
            commission_bps=commission_bps,
            min_commission=0.0,
            stamp_duty_bps=0.0,
            slippage_bps=0.0,
            lot_size=1,
            allow_fractional=True,
        ),
        books=strategy.books(),
        settlement="T0",
        terminal="mark",
    )


class _RecordingContext:
    """Small read-only strategy context that records order intents."""

    def __init__(self, trade_date, bars, amv, positions=(), *, phase="close"):
        self.trade_date = trade_date
        self.phase = phase
        self.event_time = EventTime(trade_date, phase, 1)
        self.params = {}
        self._bars = bars
        self._amv = pd.Series(amv, index=pd.to_datetime(sorted({date for frame in bars.values() for date in frame["trade_date"]})), name="amv")
        self._positions = tuple(positions)
        self.commands = []
        self._orders = ()
        self._order_sequence = 0

    def series(self, name, bars=None):
        if name != "amv":
            raise KeyError(name)
        return self._amv.loc[self._amv.index.strftime("%Y%m%d") <= self.trade_date]

    def history(self, asset, bars=None):
        key = asset.key if isinstance(asset, AssetRef) else str(asset)
        frame = self._bars[key]
        visible = frame.loc[frame["trade_date"] <= self.trade_date]
        return visible.tail(bars).copy() if bars is not None else visible.copy()

    def positions(self, book_id=None):
        return tuple(position for position in self._positions if book_id is None or position.book_id == book_id)

    def position(self, asset, book_id="main"):
        key = asset.key if isinstance(asset, AssetRef) else str(asset)
        return next((position for position in self._positions if position.asset == key and position.book_id == book_id), None)

    def orders(self, *, active_only=True, book_id=None):
        return tuple(order for order in self._orders if book_id is None or order.book_id == book_id)

    def _order_id(self):
        self._order_sequence += 1
        return f"recorded-{self._order_sequence}"

    def buy(self, asset, *, weight=None, quantity=None, book_id="main", reason="signal", timing="next_open", tif="GTC"):
        order_id = self._order_id()
        self.commands.append({"kind": "buy", "asset": asset, "weight": weight, "quantity": quantity, "book_id": book_id, "reason": reason, "timing": timing, "tif": tif, "order_id": order_id})
        return order_id

    def sell(self, asset, *, fraction=1.0, quantity=None, book_id="main", reason="signal", timing="next_open", tif="GTC"):
        order_id = self._order_id()
        self.commands.append({"kind": "sell", "asset": asset, "fraction": fraction, "quantity": quantity, "book_id": book_id, "reason": reason, "timing": timing, "tif": tif, "order_id": order_id})
        return order_id

    def target_weights(self, weights, *, book_id="main", reason="target", timing="next_open", tif="GTC"):
        order_id = self._order_id()
        self.commands.append({"kind": "target", "weights": dict(weights), "book_id": book_id, "reason": reason, "timing": timing, "tif": tif, "order_id": order_id})
        return order_id

    def stop(self, asset, price, *, book_id="main", quantity=None, tif="GTC"):
        self.commands.append({"kind": "stop", "asset": asset, "price": price, "book_id": book_id, "quantity": quantity, "tif": tif})

    def cancel(self, asset, *, book_id="main"):
        self.commands.append({"kind": "cancel", "asset": asset, "book_id": book_id})

    def cancel_order(self, order_id):
        self.commands.append({"kind": "cancel_order", "order_id": order_id})


def test_amv_production_identity_fixed_books_cost_and_portable_inputs() -> None:
    strategy = _strategy_class()()
    requirements = strategy.requirements()

    assert strategy.key == "0AMV_multidx"
    assert strategy.label == "活跃市值多指数组合"
    assert strategy.params["sleeves"] == "idx2000:0.7,idx500:0.2,idx300:0.1"
    assert strategy.params["entry_threshold"] == 4.0
    assert strategy.params["entry_floor"] == 2.0
    assert strategy.params["peak_stop"] == 0.03
    assert strategy.params["ma_window"] == 10
    assert strategy.params["amv_stop"] == -2.3
    assert strategy.params["two_day_exit"] == 3.4
    assert strategy.params["two_day_floor"] == 1.5
    assert strategy.params["rebalance"] == "none"
    assert not {"cost_bps", "cost_model", "execution_policy", "execution_param_keys"} & strategy.params.keys()
    assert not {"amv_path", "calendar_path", "amv_exit_timing", "amv_crash_same_day"} & strategy.params.keys()
    assert requirements.price_source == "warehouse"
    assert requirements.series == ("amv",)
    assert requirements.assets == tuple(asset.key for asset in _assets())
    assert [(book.book_id, book.weight) for book in strategy.books()] == [
        ("idx2000", 0.7),
        ("idx500", 0.2),
        ("idx300", 0.1),
    ]
    assert [(book.book_id, book.weight) for book in _strategy_class()({"rebalance": "daily"}).books()] == [
        ("main", 1.0),
    ]


@pytest.mark.parametrize("rebalance", ["none", "daily"])
@pytest.mark.parametrize("active", range(3))
def test_zero_weight_sleeves_match_a_single_index_run(rebalance, active) -> None:
    codes = ["idx2000", "idx500", "idx300"]
    weights = ",".join(f"{code}:{0.2 if i == active else 0}" for i, code in enumerate(codes))
    cls = _strategy_class()
    strategy = cls({"sleeves": weights, "rebalance": rebalance})
    single = cls({"sleeves": f"{codes[active]}:1", "rebalance": rebalance})
    assets = [_assets()[active]]
    assert strategy.requirements().assets == (assets[0].key,)
    assert strategy.books() == single.books()
    dates = pd.bdate_range("2024-01-01", periods=6).strftime("%Y%m%d").tolist()
    prices = {assets[0].key: {
        "open": [10.0, 10.1, 10.2, 11.0, 10.9, 10.3],
        "high": [10.1, 10.2, 10.3, 11.1, 11.0, 10.5],
        "low": [9.9, 10.0, 10.1, 10.8, 10.7, 10.1],
        "close": [10.0, 10.2, 10.3, 11.0, 10.8, 10.4],
    }}
    data = _engine_data(assets, dates, prices, [100.0, 103.0, 105.2, 103.1, 101.5, 102.5])
    actual = _run(strategy, assets, dates, data)
    expected = _run(single, assets, dates, data)
    assert actual.trades
    assert actual.trades == expected.trades
    assert actual.equity_curve == expected.equity_curve
    assert actual.metrics.to_dict() == expected.metrics.to_dict()


@pytest.mark.parametrize("sleeves", [
    "idx2000:0,idx500:0,idx300:0", "idx2000:-0.1,idx500:1",
    "idx2000:nan,idx500:1", "idx2000:inf,idx500:1", "idx2000:0,idx2000:1",
])
def test_zero_weight_support_preserves_invalid_weight_rejection(sleeves) -> None:
    with pytest.raises(ValueError):
        _strategy_class()({"sleeves": sleeves})


@pytest.mark.parametrize("rebalance", ["none", "daily"])
@pytest.mark.parametrize(
    "tail, expected",
    [
        pytest.param([108, 105, 106, 105], None, id="bounce-cancels-watch"),
        pytest.param([108, 105, 105, 104], None, id="flat-cancels-watch"),
        pytest.param([108, 105, 104.9], ("amv_stop", 2), id="another-decline"),
        pytest.param([108, 105, 103], ("amv_two_day", 2), id="two-day-during-watch"),
        pytest.param([108, 106.6, 104], ("amv_two_day", 2), id="two-day-on-shock"),
        pytest.param([105, 99], ("amv_stop", 1), id="shock-below-ma"),
    ],
)
def test_amv_shock_confirmation(rebalance, tail, expected) -> None:
    strategy = _strategy_class()({"sleeves": "idx2000:1", "rebalance": rebalance})
    amv = [100.0] * 9 + tail
    dates = pd.bdate_range("2024-01-02", periods=len(amv)).strftime("%Y%m%d").tolist()
    assets = _assets()[:1]
    price = {field: [10.0] * len(amv) for field in ("open", "high", "low", "close")}
    result = _run(strategy, assets, dates, _engine_data(assets, dates, {assets[0].key: price}, amv))

    assert [t.trade_date for t in result.trades if t.side == "buy"] == [dates[9]]
    sells = [(t.reason, t.trade_date) for t in result.trades if t.side == "sell"]
    assert sells == ([] if expected is None else [(expected[0], dates[9 + expected[1]])])


@pytest.mark.parametrize(
    "params,close,reason",
    [
        ({}, 9.6, "peak_stop"),
        ({"amv_stop_mode": "immediate"}, 10.0, "amv_stop"),
        ({"ma_window": 20}, 10.0, "amv_stop"),
    ],
)
def test_amv_shock_preserves_immediate_exits(params, close, reason) -> None:
    strategy = _strategy_class()({"sleeves": "idx2000:1", **params})
    amv = [100.0] * 9 + [108.0, 105.0]
    dates = pd.bdate_range("2024-01-02", periods=len(amv)).strftime("%Y%m%d").tolist()
    assets = _assets()[:1]
    price = {field: [10.0] * 10 + [close] for field in ("open", "high", "low", "close")}
    result = _run(strategy, assets, dates, _engine_data(assets, dates, {assets[0].key: price}, amv))

    assert [(t.reason, t.trade_date) for t in result.trades if t.side == "sell"] == [(reason, dates[-1])]


def test_amv_rejects_unknown_single_day_exit_mode() -> None:
    with pytest.raises(ValueError, match="amv_stop_mode"):
        _strategy_class()({"amv_stop_mode": "wait_forever"})


def test_amv_two_day_exit_decides_and_fills_at_same_close_and_keeps_sleeve_books() -> None:
    strategy = _strategy_class()()
    assets = _assets()
    dates = pd.bdate_range("2024-01-01", periods=6).strftime("%Y%m%d").tolist()
    prices = {
        asset.key: {
            "open": [10.0, 10.1, 10.2, 11.0, 10.9, 10.3],
            "high": [10.1, 10.2, 10.3, 11.1, 11.0, 10.5],
            "low": [9.9, 10.0, 10.1, 10.8, 10.7, 10.1],
            "close": [10.0, 10.2, 10.3, 11.0, 10.8, 10.4],
        }
        for asset in assets
    }
    data = _engine_data(assets, dates, prices, [100.0, 103.0, 105.2, 103.1, 101.5, 102.5])

    result = _run(strategy, assets, dates, data)

    buys = [trade for trade in result.trades if trade.side == "buy"]
    sells = [trade for trade in result.trades if trade.side == "sell"]
    assert len(buys) == len(sells) == 3
    assert {trade.trade_date for trade in buys} == {dates[2]}
    assert {trade.trade_date for trade in sells} == {dates[4]}
    assert {trade.reason for trade in sells} == {"amv_two_day"}
    policy = result.payload["execution_policy"]
    assert [(book["book_id"], book["weight"]) for book in policy["books"]] == [
        ("idx2000", 0.7),
        ("idx500", 0.2),
        ("idx300", 0.1),
    ]
    snapshot = next(item for item in result.payload["account_snapshots"] if item["trade_date"] == dates[3])
    assert set(snapshot["books"]) == {"idx2000", "idx500", "idx300"}
    assert all(snapshot["books"][book_id]["positions"] for book_id in snapshot["books"])
    assert result.payload["open_positions"] == []


def test_amv_peak_stop_uses_highest_held_close_and_sells_at_close() -> None:
    strategy = _strategy_class()()
    assets = _assets()
    dates = pd.bdate_range("2024-01-01", periods=5).strftime("%Y%m%d").tolist()
    price = {
        "open": [10.0, 10.1, 10.0, 10.3, 10.2],
        "high": [10.1, 10.2, 11.0, 10.6, 10.4],
        "low": [9.9, 10.0, 9.9, 10.0, 10.1],
        "close": [10.0, 10.2, 10.8, 10.4, 10.3],
    }
    prices = {asset.key: price for asset in assets}
    data = _engine_data(assets, dates, prices, [100.0, 105.0, 105.0, 105.0, 105.0])

    result = _run(strategy, assets, dates, data)

    buys = [trade for trade in result.trades if trade.side == "buy"]
    stops = [trade for trade in result.trades if trade.side == "sell" and trade.reason == "peak_stop"]
    assert len(buys) == len(stops) == 3
    assert {trade.trade_date for trade in buys} == {dates[1]}
    assert {trade.trade_date for trade in stops} == {dates[3]}
    assert all(trade.price == pytest.approx(10.4) for trade in stops)
    assert result.payload["open_positions"] == []



def test_amv_peak_stop_checks_held_close_not_the_daily_low() -> None:
    strategy = _strategy_class()()
    assets = _assets()
    dates = pd.bdate_range("2024-01-01", periods=4).strftime("%Y%m%d").tolist()
    price = {
        "open": [10.0, 10.2, 10.4, 10.4],
        "high": [10.1, 10.3, 11.0, 10.5],
        "low": [9.9, 10.1, 9.7, 9.5],
        "close": [10.0, 10.2, 10.8, 9.9],
    }
    data = _engine_data(assets, dates, {asset.key: price for asset in assets}, [100.0, 105.0, 105.0, 105.0])

    result = _run(strategy, assets, dates, data)

    buys = [trade for trade in result.trades if trade.side == "buy"]
    stops = [trade for trade in result.trades if trade.side == "sell" and trade.reason == "peak_stop"]
    assert len(buys) == len(stops) == 3
    assert {trade.trade_date for trade in buys} == {dates[1]}
    assert {trade.trade_date for trade in stops} == {dates[3]}
    assert all(trade.price == pytest.approx(9.9) for trade in stops)


def test_amv_peak_stop_close_basis_survives_intraday_wick_and_sells_after_close_breach() -> None:
    strategy = _strategy_class()()
    assets = _assets()
    dates = pd.bdate_range("2024-01-01", periods=5).strftime("%Y%m%d").tolist()
    price = {
        "open": [10.0, 10.2, 10.2, 10.3, 10.3],
        "high": [10.1, 10.3, 11.0, 10.4, 10.4],
        "low": [9.9, 10.1, 9.5, 9.5, 10.0],
        "close": [10.0, 10.2, 10.8, 10.5, 10.3],
    }
    data = _engine_data(assets, dates, {asset.key: price for asset in assets}, [100.0, 105.0, 105.0, 105.0, 105.0])
    result = _run(strategy, assets, dates, data)

    buys = [trade for trade in result.trades if trade.side == "buy"]
    stops = [trade for trade in result.trades if trade.side == "sell" and trade.reason == "peak_stop"]
    assert len(buys) == len(stops) == 3
    assert {trade.trade_date for trade in buys} == {dates[1]}
    assert {trade.trade_date for trade in stops} == {dates[4]}
    assert all(trade.price == pytest.approx(10.3) for trade in stops)
    assert result.payload["open_positions"] == []


def test_amv_same_close_exit_waits_when_current_close_has_no_volume() -> None:
    strategy = _strategy_class()()
    assets = _assets()
    dates = pd.bdate_range("2024-01-01", periods=4).strftime("%Y%m%d").tolist()
    prices = {
        asset.key: {
            "open": [10.0, 10.1, 10.2, 10.3],
            "high": [10.1, 10.2, 10.3, 10.4],
            "low": [9.9, 10.0, 10.1, 10.2],
            "close": [10.0, 10.1, 10.2, 10.3],
        }
        for asset in assets
    }
    data = _engine_data(assets, dates, prices, [100.0, 105.0, 100.0, 102.0])
    for frame in data.bars.values():
        frame.loc[2, "volume"] = 0.0

    result = _run(strategy, assets, dates, data)

    buys = [trade for trade in result.trades if trade.side == "buy"]
    sells = [trade for trade in result.trades if trade.side == "sell"]
    assert len(buys) == 3
    assert {trade.trade_date for trade in buys} == {dates[1]}
    assert sells == []
    assert len(result.payload["open_positions"]) == 3


def test_amv_rejects_retired_timing_and_absolute_path_parameters() -> None:
    strategy_class = _strategy_class()

    with pytest.raises(ValueError, match="amv_exit_timing.*own timing"):
        strategy_class({"amv_exit_timing": "close"})
    with pytest.raises(ValueError, match="amv_path.*portable"):
        strategy_class({"amv_path": "/server/private/amv_partial.npy"})


def test_amv_close_entry_uses_same_close_without_intraday_stop_order() -> None:
    strategy = _strategy_class()()
    assets = _assets()
    dates = ["20240102", "20240103"]
    prices = {
        asset.key: {
            "open": [10.0, 10.0],
            "high": [10.2, 10.2],
            "low": [9.8, 9.8],
            "close": [10.0, 10.0],
        }
        for asset in assets
    }
    data = _engine_data(assets, dates, prices, [100.0, 105.0])
    ctx = _RecordingContext(dates[-1], data.bars, [100.0, 105.0])

    strategy.on_close(ctx)

    entries = [command for command in ctx.commands if command["kind"] == "buy"]
    assert len(entries) == 3
    assert {command["timing"] for command in entries} == {"same_close"}
    assert {command["tif"] for command in entries} == {"DAY"}
    assert not [command for command in ctx.commands if command["kind"] == "stop"]


def test_amv_peak_stop_uses_held_close_high_watermark_and_close_trigger() -> None:
    strategy = _strategy_class()()
    assets = _assets()
    dates = ["20240102", "20240103", "20240104"]
    price = {
        "open": [100.0, 109.0, 105.0],
        "high": [100.0, 120.0, 105.2],
        "low": [100.0, 100.0, 104.8],
        "close": [100.0, 110.0, 105.0],
    }
    data = _engine_data(assets, dates, {asset.key: price for asset in assets}, [100.0, 100.0, 100.0])
    asset = assets[0]
    strategy.on_fill(
        _RecordingContext(dates[0], data.bars, [100.0, 100.0, 100.0]),
        FillView(
            asset=asset.key,
            book_id="idx2000",
            side="buy",
            trade_date=dates[0],
            price=100.0,
            quantity=1.0,
            fee=0.8,
            reason="amv_entry",
            position_after=1.0,
        ),
    )

    position = PositionView(
        asset=asset.key,
        book_id="idx2000",
        quantity=1.0,
        sellable_quantity=1.0,
        entry_price=100.0,
        cost_basis=100.8,
        entry_date=dates[0],
        peak=120.0,
        last_price=110.0,
    )
    above_close_stop = _RecordingContext(dates[1], data.bars, [100.0, 100.0, 100.0], [position])
    strategy.on_close(above_close_stop)
    assert not [command for command in above_close_stop.commands if command["kind"] == "sell"]
    assert not [command for command in above_close_stop.commands if command["kind"] == "stop"]

    below_close_stop = _RecordingContext(dates[2], data.bars, [100.0, 100.0, 100.0], [position])
    strategy.on_close(below_close_stop)
    peak_sells = [command for command in below_close_stop.commands if command["kind"] == "sell"]
    assert len(peak_sells) == 1
    assert peak_sells[0]["reason"] == "peak_stop"
    assert peak_sells[0]["timing"] == "same_close"
    assert peak_sells[0]["tif"] == "DAY"
    assert not [command for command in below_close_stop.commands if command["kind"] == "stop"]


def test_amv_same_close_entry_peak_starts_at_actual_close_and_ignores_high() -> None:
    strategy = _strategy_class()()
    assets = _assets()
    dates = ["20240102", "20240103"]
    price = {
        "open": [100.0, 107.0],
        "high": [120.0, 107.2],
        "low": [100.0, 106.8],
        "close": [110.0, 107.0],
    }
    data = _engine_data(assets, dates, {asset.key: price for asset in assets}, [100.0, 100.0])
    asset = assets[0]
    entry_ctx = _RecordingContext(dates[0], data.bars, [100.0, 100.0])
    strategy.on_fill(
        entry_ctx,
        FillView(
            asset=asset.key,
            book_id="idx2000",
            side="buy",
            trade_date=dates[0],
            price=110.0,
            quantity=1.0,
            fee=0.8,
            reason="amv_entry",
            position_after=1.0,
            event_time=EventTime(dates[0], "close", 1),
        ),
    )
    position = PositionView(asset.key, "idx2000", 1.0, 1.0, 110.0, 110.8, dates[0], 120.0, 110.0)
    ctx = _RecordingContext(dates[1], data.bars, [100.0, 100.0], [position])

    strategy.on_close(ctx)

    assert not [command for command in ctx.commands if command["kind"] == "sell"]


def test_amv_open_fill_price_is_not_a_peak_before_first_held_close() -> None:
    strategy = _strategy_class()()
    assets = _assets()
    dates = ["20240102"]
    price = {"open": [100.0], "high": [100.1], "low": [94.0], "close": [95.0]}
    data = _engine_data(assets, dates, {asset.key: price for asset in assets}, [100.0])
    asset = assets[0]
    open_ctx = _RecordingContext(dates[0], data.bars, [100.0], phase="open")
    strategy.on_fill(
        open_ctx,
        FillView(
            asset=asset.key,
            book_id="idx2000",
            side="buy",
            trade_date=dates[0],
            price=100.0,
            quantity=1.0,
            fee=0.8,
            reason="amv_entry",
            position_after=1.0,
            event_time=EventTime(dates[0], "open", 1),
        ),
    )
    position = PositionView(asset.key, "idx2000", 1.0, 1.0, 100.0, 100.8, dates[0], 100.0, 95.0)
    close_ctx = _RecordingContext(dates[0], data.bars, [100.0], [position])

    strategy.on_close(close_ctx)

    assert not [command for command in close_ctx.commands if command["kind"] == "sell"]


def test_amv_peak_stop_sleeve_can_enter_again_after_a_new_signal() -> None:
    strategy = _strategy_class()()
    assets = _assets()
    dates = ["20240102", "20240103", "20240104", "20240105", "20240108"]
    price = {
        "open": [10.0, 10.0, 10.4, 10.0, 10.0],
        "high": [10.1, 10.1, 12.0, 10.1, 10.1],
        "low": [9.9, 9.9, 10.3, 9.9, 9.9],
        "close": [10.0, 10.0, 10.5, 10.0, 10.0],
    }
    data = _engine_data(assets, dates, {asset.key: price for asset in assets}, [100.0, 105.0, 105.0, 105.0, 110.0])

    result = _run(strategy, assets, dates, data)

    buys = [trade for trade in result.trades if trade.side == "buy"]
    peak_sells = [trade for trade in result.trades if trade.side == "sell" and trade.reason == "peak_stop"]
    assert len(buys) == 6
    assert len(peak_sells) == 3
    assert {trade.trade_date for trade in buys[:3]} == {dates[1]}
    assert {trade.trade_date for trade in peak_sells} == {dates[3]}
    assert {trade.trade_date for trade in buys[3:]} == {dates[4]}


def test_amv_close_peak_exit_keeps_same_close_when_ma_break_also_fires() -> None:
    strategy = _strategy_class()({"ma_window": 3, "amv_stop": -10.0, "two_day_exit": 0.0})
    assets = _assets()
    dates = ["20240102", "20240103", "20240104"]
    bars = {}
    for asset in assets[:2]:
        bars[asset.key] = pd.DataFrame(
            {
                "trade_date": dates,
                "open": [100.0, 110.0, 105.0 if asset == assets[0] else 110.0],
                "high": [100.0, 110.0, 105.2 if asset == assets[0] else 110.2],
                "low": [100.0, 110.0, 104.8 if asset == assets[0] else 109.8],
                "close": [100.0, 110.0, 105.0 if asset == assets[0] else 110.0],
                "volume": [1_000.0] * len(dates),
            }
        )
    amv = [100.0, 105.0, 102.0]
    for asset in assets[:2]:
        strategy.on_fill(
            _RecordingContext(dates[0], bars, amv),
            FillView(
                asset.key, asset.code, "buy", dates[0], 100.0, 1.0, 0.0,
                "amv_entry", 1.0, event_time=EventTime(dates[0], "close", 1),
            ),
        )
    held = [
        PositionView(asset.key, asset.code, 1.0, 1.0, 100.0, 100.0, dates[0], 100.0, 110.0)
        for asset in assets[:2]
    ]
    update_ctx = _RecordingContext(dates[1], bars, amv, held)
    strategy.on_close(update_ctx)
    ctx = _RecordingContext(dates[2], bars, amv, [
        PositionView(assets[0].key, assets[0].code, 1.0, 1.0, 100.0, 100.0, dates[0], 110.0, 105.0),
        PositionView(assets[1].key, assets[1].code, 1.0, 1.0, 100.0, 100.0, dates[0], 110.0, 110.0),
    ])

    strategy.on_close(ctx)

    sells = [command for command in ctx.commands if command["kind"] == "sell"]
    by_asset = {command["asset"]: command for command in sells}
    assert by_asset[assets[0].key]["reason"] == "peak_stop"
    assert by_asset[assets[0].key]["timing"] == "same_close"
    assert by_asset[assets[1].key]["reason"] == "ma_break"
    assert by_asset[assets[1].key]["timing"] == "next_open"


def test_amv_daily_rebalance_uses_one_main_book_and_complete_targets() -> None:
    strategy_class = _strategy_class()
    strategy = strategy_class({"rebalance": "daily"})
    assets = _assets()
    dates = ["20240102", "20240103"]
    prices = {
        asset.key: {
            "open": [10.0, 10.0],
            "high": [10.2, 10.2],
            "low": [9.8, 9.8],
            "close": [10.0, 10.0],
        }
        for asset in assets
    }
    data = _engine_data(assets, dates, prices, [100.0, 100.0])
    strategy.on_fill(
        _RecordingContext(dates[0], data.bars, [100.0, 100.0]),
        FillView(assets[0].key, "main", "buy", dates[0], 10.0, 70.0, 0.56, "amv_entry", 70.0),
    )
    strategy.on_fill(
        _RecordingContext(dates[0], data.bars, [100.0, 100.0]),
        FillView(assets[1].key, "main", "buy", dates[0], 10.0, 20.0, 0.16, "amv_entry", 20.0),
    )
    positions = [
        PositionView(asset.key, "main", quantity, quantity, 10.0, 10.0, dates[0], 10.0, 10.0)
        for asset, quantity in zip(assets[:2], (70.0, 20.0))
    ]
    ctx = _RecordingContext(dates[-1], data.bars, [100.0, 100.0], positions)

    strategy.on_close(ctx)

    assert [(book.book_id, book.weight) for book in strategy.books()] == [("main", 1.0)]
    targets = [command for command in ctx.commands if command["kind"] == "target"]
    assert len(targets) == 1
    assert targets[0]["timing"] == "same_close"
    assert targets[0]["tif"] == "DAY"
    assert targets[0]["weights"] == pytest.approx(
        {assets[0].key: 0.7, assets[1].key: 0.2, assets[2].key: 0.0}
    )


def test_amv_next_open_exit_then_same_day_close_entry_is_deferred_next_open() -> None:
    strategy = _strategy_class()(
        {"ma_window": 2, "amv_stop": -10.0, "two_day_exit": 0.0, "peak_stop": 0.0}
    )
    assets = _assets()
    dates = pd.bdate_range("2024-01-02", periods=5).strftime("%Y%m%d").tolist()
    prices = {
        asset.key: {
            "open": [10.0] * len(dates),
            "high": [10.1] * len(dates),
            "low": [9.9] * len(dates),
            "close": [10.0] * len(dates),
        }
        for asset in assets
    }
    data = _engine_data(assets, dates, prices, [100.0, 105.0, 104.0, 110.0, 110.0])

    result = _run(strategy, assets, dates, data)

    buys = [trade for trade in result.trades if trade.side == "buy"]
    sells = [trade for trade in result.trades if trade.side == "sell"]
    assert len(buys) == 6
    assert len(sells) == 3
    assert {trade.reason for trade in buys} == {"amv_entry"}
    assert {trade.trade_date for trade in buys[:3]} == {dates[1]}
    assert {trade.trade_date for trade in sells} == {dates[3]}
    assert {trade.reason for trade in sells} == {"ma_break"}
    assert {trade.trade_date for trade in buys[3:]} == {dates[4]}


def test_amv_daily_rebalance_uses_real_main_ledger_and_preserves_close_peak() -> None:
    strategy = _strategy_class()({"rebalance": "daily", "peak_stop": 0.04})
    assets = _assets()
    dates = pd.bdate_range("2024-01-02", periods=5).strftime("%Y%m%d").tolist()
    prices = {}
    for index, asset in enumerate(assets):
        if index == 0:
            values = {
                "open": [10.0, 10.0, 11.8, 10.6, 10.5],
                "high": [10.1, 10.2, 12.0, 10.8, 10.7],
                "low": [9.9, 9.8, 10.5, 10.5, 10.4],
                "close": [10.0, 10.0, 11.0, 10.6, 10.5],
            }
        else:
            values = {
                "open": [10.0] * len(dates),
                "high": [10.1] * len(dates),
                "low": [9.9] * len(dates),
                "close": [10.0] * len(dates),
            }
        prices[asset.key] = values
    data = _engine_data(assets, dates, prices, [100.0, 105.0, 105.0, 105.0, 105.0])

    result = _run(strategy, assets, dates, data)

    peak_sales = [
        trade for trade in result.trades
        if trade.side == "sell" and trade.asset == assets[0] and trade.reason == "peak_stop"
    ]
    assert len(peak_sales) == 1
    assert peak_sales[0].trade_date == dates[4]
    assert peak_sales[0].price == pytest.approx(10.5)
    assert all(trade.book_id == "main" for trade in result.trades)
    assert result.payload["execution_policy"]["books"] == [{"book_id": "main", "weight": 1.0}]
    assert {position["asset"] for position in result.payload["open_positions"]} == {
        assets[1].key, assets[2].key,
    }
    assert all(position["book_id"] == "main" for position in result.payload["open_positions"])
    assert all(set(snapshot["books"]) == {"main"} for snapshot in result.payload["account_snapshots"])

