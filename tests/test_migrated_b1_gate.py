from __future__ import annotations

import importlib.util
import random
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.backtest.data import EngineData
from app.backtest.engine import BacktestEngine
from app.backtest.data import DataRequirements
from app.backtest.account import PositionView
from app.backtest.costs import TradeCost
from app.backtest.orders import BookSpec, ExecutionPolicy, FillView, OrderView
from app.backtest.strategy import EventTime
from app.core.config import PathSettings, Settings
from app.data.storage.parquet_store import MarketDataStore
from app.market.scope import AdjustMode, AssetRef, AssetType, MarketScope
from app.market.strategy_inputs import prepare_engine_data


_STRATEGY_PATH = Path(__file__).resolve().parents[1] / "strategies" / "b1-gate-v5.py"


def _strategy_class():
    spec = importlib.util.spec_from_file_location("qbw_migrated_b1_gate_v5", _STRATEGY_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load active B1 strategy source: {_STRATEGY_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.B1GateV5DecisionStrategy


def _asset(code: str) -> AssetRef:
    return AssetRef(asset_type=AssetType.STOCK, code=code)


def _run(
    strategy,
    assets: list[AssetRef],
    dates: list[str],
    bars: dict[str, pd.DataFrame],
    amv: list[float],
    *,
    selections=None,
    features=None,
    initial_cash: float = 1_000_000.0,
    execution_policy: ExecutionPolicy | None = None,
):
    data = EngineData(
        bars=bars,
        series={"amv": pd.Series(amv, index=pd.to_datetime(dates), name="amv")},
        features=features or {},
        selections=selections or {},
        provenance={"fixture": "b1 intent"},
    )
    scope = MarketScope(assets=assets, start_date=dates[0], end_date=dates[-1])
    return BacktestEngine().run(
        strategy,
        data,
        scope,
        initial_cash=initial_cash,
        execution_policy=execution_policy or _b1_policy(strategy),
    )


def _b1_policy(
    strategy,
    *,
    commission_bps: float = 0.0,
    fee_schedule=(('20000101', 0.9, 10.9), ('20230828', 0.9, 5.9)),
) -> ExecutionPolicy:
    """Tests pass a complete historical T1/100-share policy explicitly."""
    return ExecutionPolicy(
        cost=TradeCost(
            commission_bps=commission_bps,
            min_commission=0.0,
            stamp_duty_bps=0.0,
            slippage_bps=0.0,
            lot_size=100,
            allow_fractional=False,
        ),
        fee_schedule=tuple(fee_schedule),
        books=strategy.books(),
        settlement="T1",
        terminal="mark",
    )


def _flat_bars(dates: list[str], *, close: float = 10.0) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "trade_date": dates,
            "open": [close] * len(dates),
            "high": [close + 0.1] * len(dates),
            "low": [close - 0.1] * len(dates),
            "close": [close] * len(dates),
            "volume": [10_000.0] * len(dates),
        }
    )


class _RecordingContext:
    """Minimal read-only strategy context that records submitted order intent."""

    def __init__(self, trade_date, bars, amv, positions=(), *, selections=None, features=None):
        self.trade_date = trade_date
        self.phase = "close"
        self.event_time = EventTime(trade_date, "close", 1)
        self.params = {}
        self._bars = bars
        dates = sorted({date for frame in bars.values() for date in frame["trade_date"]})
        self._amv = pd.Series(amv, index=pd.to_datetime(dates), name="amv")
        self._positions = tuple(positions)
        self._selections = selections or {}
        self._features = features or {}
        self.commands = []
        self._orders = ()
        self._order_sequence = 0

    def normalize_quantity(
        self,
        quantity,
        *,
        available_quantity=None,
        below_minimum="skip",
        allow_full_exit=True,
    ):
        rounded = float(int(float(quantity) / 100.0) * 100.0)
        if rounded <= 0:
            return available_quantity if below_minimum == "all" else 0.0
        if available_quantity is not None and rounded >= available_quantity:
            return available_quantity if allow_full_exit else 0.0
        return min(rounded, available_quantity) if available_quantity is not None else rounded

    def series(self, name, bars=None):
        if name != "amv":
            raise KeyError(name)
        return self._amv.loc[self._amv.index.strftime("%Y%m%d") <= self.trade_date]

    def histories(self, assets, bars=None):
        return {key: self.history(key, bars) for key in assets}

    def history(self, asset, bars=None, *, after=None):
        key = asset.key if isinstance(asset, AssetRef) else str(asset)
        frame = self._bars[key]
        visible = frame.loc[frame["trade_date"] <= self.trade_date]
        if after is not None:
            visible = visible.loc[visible["trade_date"].astype(str) > str(after)]
        return visible.tail(bars).copy() if bars is not None else visible.copy()

    def positions(self, book_id=None):
        return tuple(position for position in self._positions if book_id is None or position.book_id == book_id)

    def position(self, asset, book_id="main"):
        key = asset.key if isinstance(asset, AssetRef) else str(asset)
        return next((position for position in self._positions if position.asset == key and position.book_id == book_id), None)

    def selection(self, name="b1", as_of=None):
        frame = self._selections.get(name, pd.DataFrame())
        if frame.empty:
            return []
        visible = frame.loc[frame["trade_date"].astype(str) == self.trade_date]
        return visible.to_dict("records")

    def feature(self, name, asset=None):
        frame = self._features.get(name, pd.DataFrame())
        if frame.empty:
            return None
        visible = frame.loc[frame["trade_date"].astype(str) <= self.trade_date]
        if asset is not None:
            key = asset.key if isinstance(asset, AssetRef) else str(asset)
            visible = visible.loc[visible["asset"].astype(str) == key]
        if visible.empty:
            return None
        return visible.iloc[-1].to_dict()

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

    def cancel(self, asset, *, book_id="main"):
        self.commands.append({"kind": "cancel", "asset": asset, "book_id": book_id})

    def cancel_order(self, order_id):
        self.commands.append({"kind": "cancel_order", "order_id": order_id})


def _order_view(ctx, *, order_id, asset, side, reason, status, timing="same_close", filled=0.0):
    event = EventTime(ctx.trade_date, "close", 1)
    return OrderView(
        order_id=order_id,
        parent_order_id=None,
        asset=asset,
        book_id="main",
        side=side,
        order_type="market",
        status=status,
        timing=timing,
        tif="DAY",
        requested_quantity=None,
        filled_quantity=filled,
        remaining_quantity=None if status == "filled" else 1_000.0 - filled,
        reason=reason,
        status_reason="test",
        submitted_at=event,
        updated_at=event,
    )


def test_b1_v5_defaults_keep_decisions_and_declare_main_book() -> None:
    strategy_class = _strategy_class()
    strategy = strategy_class()
    params = strategy.params
    requirements = strategy.requirements()

    assert strategy.key == "b1-gate-v5"
    assert strategy.label == "B1"
    assert params["max_positions"] == 3
    assert params["hold_days"] == 999
    assert params["min_gain"] == 3.0
    assert params["stop_loss"] == 10.0
    assert params["exclude_st"] is True
    assert params["big_vol_mult"] == 2.0
    assert params["big_drop"] == 0.0
    assert params["white_trim"] is True
    assert params["readd_on_signal"] is True
    assert params["shadow_exit"] is True
    assert params["shadow_bear_trim"] == pytest.approx(0.6667)
    assert params["shadow_vol_mult"] == 2.0
    assert params["shadow_range_min"] == 6.0
    assert params["shadow_shadow_min"] == 2.0
    assert params["shadow_body_ratio"] == pytest.approx(0.45)
    assert params["shadow_high_ratio"] == pytest.approx(0.97)
    assert params["entry_threshold"] == 4.0
    assert params["entry_floor"] == 2.0
    assert params["amv_stop"] == -2.3
    assert params["two_day_exit"] == 3.4
    assert params["two_day_floor"] == 1.5
    assert params["ma_window"] == 10
    assert params["seed"] == 42
    assert params["mv_min"] == 0.0
    assert params["mv_max"] == 1e9
    assert params["amv_liquidate"] is True
    assert params["amv_exit_mode"] == "full"
    assert params["amv_fast_ma"] == 0
    assert params["amv_trim_ma"] == 10
    assert not {"cost_bps", "cost_model", "execution_policy", "execution_param_keys"} & params.keys()
    assert not {"initial_cash", "amv_path", "calendar_path"} & params.keys()
    assert params["amv_exit_timing"] == "close"
    assert params["amv_crash_same_day"] is False
    assert requirements.universe == "all_a"
    assert requirements.price_source == "warehouse"
    assert requirements.series == ("amv",)
    assert requirements.selection == "b1"
    assert requirements.features == ("st_status",)
    assert requirements.bars.fields == ("open", "high", "low", "close", "volume")
    assert [(book.book_id, book.weight) for book in strategy.books()] == [("main", 1.0)]
    assert "circ_mv" not in requirements.features
    assert "circ_mv" in strategy_class({"mv_min": 100.0}).requirements().features


def test_b1_amv_exit_timing_defaults_to_next_close_and_legacy_override_is_broad() -> None:
    strategy_class = _strategy_class()
    strategy = strategy_class()

    assert strategy.params["amv_exit_timing"] == "close"
    assert strategy.params["amv_crash_same_day"] is False
    assert strategy_class({"amv_exit_timing": "open"}).params["amv_exit_timing"] == "open"
    assert strategy_class({"amv_exit_timing": "close"}).params["amv_exit_timing"] == "close"


def test_b1_select_candidates_is_read_only_and_preserves_rank_order() -> None:
    strategy = _strategy_class()()
    assets = [_asset(code) for code in ("000031.SZ", "000032.SZ", "000033.SZ")]
    dates = ["20240102", "20240103"]
    selections = {
        "b1": pd.DataFrame(
            {
                "trade_date": [dates[-1]] * 3,
                "code": [assets[0].code, assets[1].code, assets[2].code],
                "score": [2.0, 5.0, 5.0],
            }
        )
    }
    ctx = _RecordingContext(
        dates[-1],
        {asset.key: _flat_bars(dates) for asset in assets},
        [100.0, 105.0],
        selections=selections,
    )

    candidates = strategy.select_candidates(ctx)

    assert [(row["code"], row["score"]) for row in candidates] == [
        (assets[1].code, 5.0), (assets[2].code, 5.0), (assets[0].code, 2.0),
    ]
    assert ctx.commands == []


def test_b1_select_candidates_accepts_closed_two_percent_pct_boundaries_only() -> None:
    strategy = _strategy_class()()
    assets = [_asset(code) for code in ("000041.SZ", "000042.SZ", "000043.SZ", "000044.SZ")]
    dates = ["20240102", "20240103"]
    closes = [98.0, 102.0, 97.99, 102.01]
    bars = {}
    for asset, current_close in zip(assets, closes):
        frame = _flat_bars(dates, close=100.0)
        frame.loc[1, "close"] = current_close
        bars[asset.key] = frame
    selections = {
        "b1": pd.DataFrame(
            {"trade_date": [dates[-1]] * len(assets), "code": [asset.code for asset in assets], "score": [4.0] * len(assets)}
        )
    }
    ctx = _RecordingContext(dates[-1], bars, [100.0, 105.0], selections=selections)

    candidates = strategy.select_candidates(ctx)

    assert {row["code"] for row in candidates} == {assets[0].code, assets[1].code}


def test_b1_select_candidates_returns_empty_for_empty_panel_without_clearing_positions() -> None:
    strategy = _strategy_class()()
    asset = _asset("000034.SZ")
    dates = ["20240102", "20240103"]
    position = PositionView(asset.key, "main", 100.0, 100.0, 10.0, 10.0, dates[0], 10.0, 10.0)
    ctx = _RecordingContext(
        dates[-1], {asset.key: _flat_bars(dates)}, [100.0, 105.0], [position],
        selections={"b1": pd.DataFrame(columns=["trade_date", "code", "score"])},
    )

    assert strategy.select_candidates(ctx) == []
    assert ctx.commands == []


@pytest.mark.parametrize(
    ("amv", "params", "reason"),
    [
        ([100.0, 105.0, 100.0], {"amv_stop": -2.3}, "amv_stop"),
        ([100.0, 105.0, 103.0, 99.7], {"amv_stop": -10.0}, "amv_two_day"),
        ([100.0] * 9 + [99.8], {}, "amv_ma_break"),
    ],
)
@pytest.mark.parametrize(
    ("timing", "same_day", "expected"),
    [("close", False, "next_close"), ("open", False, "next_open"), ("close", True, "same_close")],
)
def test_b1_amv_exit_reason_uses_configured_phase_and_broad_same_day_override(
    amv, params, reason, timing, same_day, expected
) -> None:
    strategy_class = _strategy_class()
    asset = _asset("000099.SZ")
    dates = pd.bdate_range("2024-01-02", periods=len(amv)).strftime("%Y%m%d").tolist()
    bars = {asset.key: _flat_bars(dates)}
    positions = [
        PositionView(asset.key, "main", 1_000.0, 1_000.0, 10.0, 10.0, dates[0], 10.0, 10.0)
    ]
    settings = {"shadow_exit": False, "white_trim": False, "stop_loss": 0.0, **params,
                "amv_exit_timing": timing, "amv_crash_same_day": same_day}
    strategy = strategy_class(settings)
    ctx = _RecordingContext(dates[-1], bars, amv, positions)
    strategy.on_fill(
        ctx,
        FillView(asset.key, "main", "buy", dates[0], 10.0, 1_000.0, 0.0, "fixture", 1_000.0),
    )

    strategy.on_close(ctx)

    exits = [command for command in ctx.commands if command["kind"] == "sell"]
    assert len(exits) == 1
    assert exits[0]["reason"] == reason
    assert exits[0]["timing"] == expected
    assert exits[0]["tif"] == "DAY"


def test_b1_amv_two_day_entry_change_keeps_additive_percent_rule() -> None:
    strategy = _strategy_class()({"ma_window": 10, "shadow_exit": False, "white_trim": False})
    dates = pd.bdate_range("2024-01-02", periods=3).strftime("%Y%m%d").tolist()
    asset = _asset("000098.SZ")
    ctx = _RecordingContext(dates[-1], {asset.key: _flat_bars(dates)}, [100.0, 101.97, 104.0094])

    strategy.on_close(ctx)

    # Compounding the two changes would exceed 4%; the established additive rule is 3.97%.
    assert strategy._gate_open is False
    assert not [command for command in ctx.commands if command["kind"] == "buy"]


@pytest.mark.parametrize(
    ("timing", "same_day", "expected_date_offset", "expected_price"),
    [("close", False, 4, 8.0), ("open", False, 4, 8.5), ("close", True, 3, 7.0)],
)
def test_b1_amv_exit_executes_at_the_declared_daily_price(
    timing, same_day, expected_date_offset, expected_price
) -> None:
    strategy_class = _strategy_class()
    asset = _asset("000096.SZ")
    dates = pd.bdate_range("2024-01-02", periods=5).strftime("%Y%m%d").tolist()
    frame = _flat_bars(dates)
    frame.loc[3, ["open", "high", "low", "close"]] = [9.0, 9.2, 6.8, 7.0]
    frame.loc[4, ["open", "high", "low", "close"]] = [8.5, 8.7, 7.8, 8.0]
    selections = {"b1": pd.DataFrame({"trade_date": [dates[1]], "code": [asset.code], "score": [2.0]})}
    amv = [100.0, 105.0, 105.0, 100.0, 100.0]
    params = {
        "max_positions": 1,
        "amv_exit_timing": timing,
        "amv_crash_same_day": same_day,
        "shadow_exit": False,
        "white_trim": False,
        "stop_loss": 0.0,
    }

    result = _run(strategy_class(params), [asset], dates, {asset.key: frame}, amv, selections=selections)

    sells = [trade for trade in result.trades if trade.side == "sell"]
    assert len(sells) == 1
    assert sells[0].reason == "amv_stop"
    assert sells[0].trade_date == dates[expected_date_offset]
    assert sells[0].price == pytest.approx(expected_price)


def test_b1_same_close_entry_order_reserves_slot_until_terminal_rejection() -> None:
    strategy_class = _strategy_class()
    assets = [_asset("000098.SZ"), _asset("000097.SZ")]
    dates = ["20240102", "20240103", "20240104", "20240105"]
    bars = {asset.key: _flat_bars(dates) for asset in assets}
    strategy = strategy_class(
        {"max_positions": 1, "shadow_exit": False, "white_trim": False, "stop_loss": 0.0}
    )
    selection = {"b1": pd.DataFrame({"trade_date": [dates[1]] * 2, "code": [a.code for a in assets], "score": [2.0, 1.0]})}
    full_amv = [100.0, 105.0, 105.0, 105.0]
    first_ctx = _RecordingContext(dates[1], bars, full_amv, selections=selection)

    strategy.on_close(first_ctx)

    first_entries = [command for command in first_ctx.commands if command["kind"] == "buy"]
    assert len(first_entries) == 1
    assert first_entries[0]["timing"] == "same_close"
    assert first_entries[0]["tif"] == "DAY"
    first = first_entries[0]

    accepted_ctx = _RecordingContext(
        dates[2], bars, full_amv,
        selections={"b1": pd.DataFrame({"trade_date": [dates[2]] * 2, "code": [a.code for a in assets], "score": [2.0, 1.0]})},
    )
    strategy.on_order(accepted_ctx, _order_view(
        accepted_ctx, order_id=first["order_id"], asset=first["asset"], side="buy",
        reason="b1_entry", status="accepted",
    ))
    strategy.on_close(accepted_ctx)
    assert not [command for command in accepted_ctx.commands if command["kind"] == "buy"]

    rejected_ctx = _RecordingContext(
        dates[3], bars, full_amv,
        selections={"b1": pd.DataFrame({"trade_date": [dates[3]] * 2, "code": [a.code for a in assets], "score": [2.0, 1.0]})},
    )
    strategy.on_order(rejected_ctx, _order_view(
        rejected_ctx, order_id=first["order_id"], asset=first["asset"], side="buy",
        reason="b1_entry", status="rejected",
    ))
    strategy.on_close(rejected_ctx)
    assert len([command for command in rejected_ctx.commands if command["kind"] == "buy"]) == 1


def test_b1_stock_stop_waits_for_two_close_confirmations_then_sells_same_close() -> None:
    strategy = _strategy_class()({"shadow_exit": False, "white_trim": False})
    asset = _asset("000095.SZ")
    dates = ["20240102", "20240103", "20240104", "20240105"]
    frame = _flat_bars(dates)
    frame.loc[2:, "close"] = [8.9, 8.8]
    bars = {asset.key: frame}
    amv = [100.0, 105.0, 105.0, 105.0]
    first_ctx = _RecordingContext(dates[2], bars, amv, [
        PositionView(asset.key, "main", 1_000.0, 1_000.0, 10.0, 10.0, dates[0], 10.0, 8.9)
    ])
    strategy.on_fill(first_ctx, FillView(asset.key, "main", "buy", dates[0], 10.0, 1_000.0, 0.0, "fixture", 1_000.0))

    strategy.on_close(first_ctx)

    assert not [command for command in first_ctx.commands if command["kind"] == "sell"]
    second_ctx = _RecordingContext(dates[3], bars, amv, [
        PositionView(asset.key, "main", 1_000.0, 1_000.0, 10.0, 10.0, dates[0], 10.0, 8.8)
    ])
    strategy.on_close(second_ctx)
    exits = [command for command in second_ctx.commands if command["kind"] == "sell"]
    assert len(exits) == 1
    assert exits[0]["reason"] == "stop_loss"
    assert exits[0]["timing"] == "same_close"
    assert exits[0]["tif"] == "DAY"


def test_b1_shadow_stage_advances_only_after_fill_not_rejection() -> None:
    strategy = _strategy_class()({"white_trim": False, "stop_loss": 0.0})
    asset = _asset("000094.SZ")
    dates = pd.bdate_range("2024-01-02", periods=62).strftime("%Y%m%d").tolist()
    close = [21.3] * len(dates)
    frame = pd.DataFrame(
        {
            "trade_date": dates,
            "open": close,
            "high": [value + 0.1 for value in close],
            "low": [value - 0.1 for value in close],
            "close": close,
            "volume": [10_000.0] * len(dates),
        }
    )
    frame.loc[60, ["open", "high", "low", "close", "volume"]] = [22.5, 23.0, 20.5, 21.8, 50_000.0]
    bars = {asset.key: frame}
    amv = [100.0, 105.0, *([105.0] * (len(dates) - 2))]
    position = PositionView(asset.key, "main", 900.0, 900.0, 21.3, 21.3, dates[0], 21.3, 21.3)
    strategy.on_fill(
        _RecordingContext(dates[0], bars, amv),
        FillView(asset.key, "main", "buy", dates[0], 21.3, 900.0, 0.0, "fixture", 900.0),
    )
    ctx = _RecordingContext(dates[60], bars, amv, [position])

    strategy.on_close(ctx)

    first = next(command for command in ctx.commands if command["kind"] == "sell")
    assert first["reason"] == "shadow_bear"
    assert first["timing"] == "same_close"
    assert first["tif"] == "DAY"
    assert strategy.orders.positions[asset.key].shadow_stage == 0
    strategy.on_order(ctx, _order_view(
        ctx, order_id=first["order_id"], asset=asset.key, side="sell",
        reason="shadow_bear", status="rejected",
    ))
    assert strategy.orders.positions[asset.key].shadow_stage == 0

    ctx2 = _RecordingContext(dates[61], bars, amv, [position])
    strategy.on_close(ctx2)
    second = next(command for command in ctx2.commands if command["kind"] == "sell")
    strategy.on_order(ctx2, _order_view(
        ctx2, order_id=second["order_id"], asset=asset.key, side="sell",
        reason="shadow_bear", status="filled",
    ))
    strategy.on_fill(
        ctx2,
        FillView(
            asset.key, "main", "sell", dates[61], 21.3, 600.0, 0.0,
            "shadow_bear", 300.0, order_id=second["order_id"],
            event_time=EventTime(dates[61], "close", 2),
        ),
    )
    assert strategy.orders.positions[asset.key].shadow_stage == 2


def test_b1_white_rearm_waits_for_fill_and_readds_from_current_selection() -> None:
    strategy = _strategy_class()({"shadow_exit": False, "stop_loss": 0.0})
    asset = _asset("000093.SZ")
    dates = pd.bdate_range("2024-01-02", periods=24).strftime("%Y%m%d").tolist()
    close = [20.0] * 20 + [19.0, 18.8, 18.6, 18.5]
    frame = pd.DataFrame(
        {
            "trade_date": dates,
            "open": close,
            "high": [value + 0.1 for value in close],
            "low": [value - 0.1 for value in close],
            "close": close,
            "volume": [10_000.0] * len(dates),
        }
    )
    bars = {asset.key: frame}
    amv = [100.0, 105.0, *([105.0] * (len(dates) - 2))]
    position = PositionView(asset.key, "main", 900.0, 900.0, 20.0, 20.0, dates[0], 20.0, close[-2])
    strategy.on_fill(
        _RecordingContext(dates[0], bars, amv),
        FillView(asset.key, "main", "buy", dates[0], 20.0, 900.0, 0.0, "fixture", 900.0),
    )
    prior_ctx = _RecordingContext(dates[20], bars, amv, [position])
    strategy.on_close(prior_ctx)
    assert not [command for command in prior_ctx.commands if command["kind"] == "sell"]

    ctx = _RecordingContext(dates[21], bars, amv, [position])

    strategy.on_close(ctx)

    first = next(command for command in ctx.commands if command["kind"] == "sell")
    assert first["reason"] == "white_trim"
    assert first["timing"] == "same_close"
    assert not [command for command in ctx.commands if command["kind"] == "buy"]
    assert not strategy.orders.positions[asset.key].rearm
    assert strategy.orders.positions[asset.key].below_white >= 2
    strategy.on_order(ctx, _order_view(
        ctx, order_id=first["order_id"], asset=asset.key, side="sell",
        reason="white_trim", status="rejected",
    ))
    assert not strategy.orders.positions[asset.key].rearm

    ctx2 = _RecordingContext(
        dates[22], bars, amv,
        [PositionView(asset.key, "main", 900.0, 900.0, 20.0, 20.0, dates[0], 20.0, close[-1])],
        selections={"b1": pd.DataFrame({"trade_date": [dates[22]], "code": [asset.code], "score": [2.0]})},
    )
    strategy.on_close(ctx2)
    second = next(command for command in ctx2.commands if command["kind"] == "sell")
    strategy.on_order(ctx2, _order_view(
        ctx2, order_id=second["order_id"], asset=asset.key, side="sell",
        reason="white_trim", status="filled",
    ))
    strategy.on_fill(
        ctx2,
        FillView(
            asset.key, "main", "sell", dates[22], 18.6, 300.0, 0.0,
            "white_trim", 600.0, order_id=second["order_id"],
            event_time=EventTime(dates[22], "close", 2),
        ),
    )
    assert strategy.orders.last_sell_dates[asset.key] == dates[22]
    assert not [command for command in ctx2.commands if command["kind"] == "buy"]

    strategy._gate_open = True
    next_ctx = _RecordingContext(
        dates[23], bars, amv,
        [PositionView(asset.key, "main", 600.0, 600.0, 20.0, 20.0, dates[0], 20.0, close[-1])],
        selections={"b1": pd.DataFrame({"trade_date": [dates[23]], "code": [asset.code], "score": [2.0]})},
    )
    strategy.on_close(next_ctx)
    readds = [command for command in next_ctx.commands if command["kind"] == "buy"]
    assert len(readds) == 1
    assert readds[0]["reason"] == "b1_readd"
    assert readds[0]["quantity"] == 300.0
    assert readds[0]["timing"] == "same_close"
    assert readds[0]["tif"] == "DAY"


@pytest.mark.parametrize(
    ("case", "current_close", "amv", "features", "params", "should_readd"),
    [
        ("gate_closed", 10.0, [100.0, 105.0, 100.0], {}, {}, False),
        ("pending_sell", 10.0, [100.0, 105.0, 105.0], {}, {}, False),
        ("st", 10.0, [100.0, 105.0, 105.0], {"st_status": {"is_st": True}}, {}, False),
        ("pct", 10.21, [100.0, 105.0, 105.0], {}, {}, False),
        (
            "market_value",
            10.0,
            [100.0, 105.0, 105.0],
            {"circ_mv": {"circ_mv_yi": 400.0}},
            {"mv_min": 100.0, "mv_max": 300.0},
            False,
        ),
        ("eligible_next_day", 10.1, [100.0, 105.0, 105.0], {}, {}, True),
    ],
)
def test_b1_readd_requires_open_gate_and_full_current_day_candidate_filters(
    case, current_close, amv, features, params, should_readd
) -> None:
    strategy_class = _strategy_class()
    asset = _asset("000094.SZ")
    dates = pd.bdate_range("2024-01-02", periods=3).strftime("%Y%m%d").tolist()
    frame = _flat_bars(dates, close=10.0)
    frame.loc[2, "close"] = current_close
    bars = {asset.key: frame}
    selection = {
        "b1": pd.DataFrame({"trade_date": [dates[2]], "code": [asset.code], "score": [2.0]})
    }
    feature_frames = {}
    for feature_name, values in features.items():
        feature_frames[feature_name] = pd.DataFrame(
            {
                "trade_date": [dates[2]],
                "asset": [asset.key],
                "code": [asset.code],
                **values,
            }
        )
    strategy = strategy_class(
        {"max_positions": 1, "shadow_exit": False, "white_trim": False, "stop_loss": 0.0, **params}
    )
    strategy.on_fill(
        _RecordingContext(dates[0], bars, amv),
        FillView(asset.key, "main", "buy", dates[0], 10.0, 900.0, 0.0, "fixture", 900.0),
    )
    strategy.orders.positions[asset.key].rearm = True
    strategy.orders.last_sell_dates[asset.key] = dates[1]
    strategy._gate_open = True
    if case == "pending_sell":
        strategy.orders.pending_sales["unfilled-trim"] = {
            "asset": asset.key,
            "reason": "white_trim",
            "timing": "same_close",
            "transitions": {"white_trim": True},
            "applied": False,
        }
    ctx = _RecordingContext(
        dates[2], bars, amv,
        [PositionView(asset.key, "main", 600.0, 600.0, 10.0, 10.0, dates[0], 10.0, current_close)],
        selections=selection,
        features=feature_frames,
    )

    strategy.on_close(ctx)

    readds = [command for command in ctx.commands if command["kind"] == "buy" and command["reason"] == "b1_readd"]
    assert bool(readds) is should_readd, case


def test_b1_next_close_full_sell_blocks_same_day_reentry_but_allows_next_day() -> None:
    strategy = _strategy_class()({"max_positions": 1, "shadow_exit": False, "white_trim": False, "stop_loss": 0.0})
    asset = _asset("000095.SZ")
    dates = pd.bdate_range("2024-01-02", periods=3).strftime("%Y%m%d").tolist()
    frame = _flat_bars(dates, close=10.0)
    frame.loc[1, "close"] = 10.1
    frame.loc[2, "close"] = 10.2
    bars = {asset.key: frame}
    amv = [100.0, 105.0, 105.0]
    strategy.on_fill(
        _RecordingContext(dates[0], bars, amv),
        FillView(asset.key, "main", "buy", dates[0], 10.0, 900.0, 0.0, "fixture", 900.0),
    )
    strategy._gate_open = True
    position = PositionView(asset.key, "main", 900.0, 900.0, 10.0, 10.0, dates[0], 10.0, 10.0)
    fill_ctx = _RecordingContext(dates[1], bars, amv, [position])
    order_id = "next-close-full-exit"
    strategy.orders.pending_sales[order_id] = {
        "asset": asset.key,
        "reason": "amv_stop",
        "timing": "next_close",
        "transitions": {},
        "applied": False,
    }
    strategy.on_order(
        fill_ctx,
        _order_view(
            fill_ctx, order_id=order_id, asset=asset.key, side="sell",
            reason="amv_stop", status="filled", timing="next_close",
        ),
    )
    strategy.on_fill(
        fill_ctx,
        FillView(
            asset.key, "main", "sell", dates[1], 10.1, 900.0, 0.0,
            "amv_stop", 0.0, order_id=order_id,
            event_time=EventTime(dates[1], "close", 0),
        ),
    )
    assert strategy.orders.last_sell_dates[asset.key] == dates[1]

    same_day = _RecordingContext(
        dates[1], bars, amv,
        selections={"b1": pd.DataFrame({"trade_date": [dates[1]], "code": [asset.code], "score": [2.0]})},
    )
    strategy.on_close(same_day)
    assert not [command for command in same_day.commands if command["kind"] == "buy"]

    next_day = _RecordingContext(
        dates[2], bars, amv,
        selections={"b1": pd.DataFrame({"trade_date": [dates[2]], "code": [asset.code], "score": [2.0]})},
    )
    strategy.on_close(next_day)
    entries = [command for command in next_day.commands if command["kind"] == "buy"]
    assert len(entries) == 1
    assert entries[0]["reason"] == "b1_entry"


def test_b1_selection_ranking_seed_and_real_fee_use_same_close_and_terminal_mark() -> None:
    strategy_class = _strategy_class()
    assets = [_asset("000001.SZ"), _asset("000002.SZ"), _asset("000003.SZ")]
    dates = pd.bdate_range("2024-01-02", periods=5).strftime("%Y%m%d").tolist()
    bars = {asset.key: _flat_bars(dates) for asset in assets}
    selection_day = dates[1]
    selections = {
        "b1": pd.DataFrame(
            {
                "trade_date": [selection_day] * 3,
                "code": [assets[0].code, assets[1].code, assets[2].code],
                "score": [30.0, 10.0, 20.0],
            }
        )
    }
    features = {
        "st_status": pd.DataFrame(
            {"trade_date": [selection_day], "asset": [assets[0].key], "code": [assets[0].code], "is_st": [True]}
        )
    }
    amv = [100.0, 105.0, 105.0, 105.0, 105.0]
    params = {
        "max_positions": 1,
        "exclude_st": True,
        "shadow_exit": False,
        "white_trim": False,
        "readd_on_signal": False,
        "hold_days": 999,
        "stop_loss": 0.0,
        "seed": 42,
    }
    eligible = [assets[2].code, assets[1].code]
    expected_code = random.Random(f"42:{selection_day}").sample(eligible, k=1)[0]

    first = _run(strategy_class(params), assets, dates, bars, amv, selections=selections, features=features)
    second = _run(strategy_class(params), assets, dates, bars, amv, selections=selections, features=features)

    buys = [trade for trade in first.trades if trade.side == "buy"]
    assert len(buys) == 1
    assert buys[0].asset.code == expected_code
    assert buys[0].trade_date == dates[1]
    assert buys[0].fee == pytest.approx(buys[0].amount * 0.9 / 10_000)
    assert [(trade.asset.key, trade.trade_date) for trade in first.trades] == [
        (trade.asset.key, trade.trade_date) for trade in second.trades
    ]
    assert [trade for trade in first.trades if trade.side == "sell"] == []
    assert len(first.payload["open_positions"]) == 1
    assert first.payload["open_positions"][0]["asset"] == next(asset.key for asset in assets if asset.code == expected_code)


def test_b1_v5_two_day_amv_close_signal_fills_at_next_close() -> None:
    strategy_class = _strategy_class()
    asset = _asset("000005.SZ")
    dates = pd.bdate_range("2024-01-02", periods=8).strftime("%Y%m%d").tolist()
    bars = {asset.key: _flat_bars(dates)}
    selections = {
        "b1": pd.DataFrame({"trade_date": [dates[1]], "code": [asset.code], "score": [2.0]})
    }
    amv = [100.0, 105.0, 105.0, 103.0, 101.25, 101.25, 101.25, 101.25]
    params = {"max_positions": 1, "shadow_exit": False, "white_trim": False, "stop_loss": 0.0}

    result = _run(strategy_class(params), [asset], dates, bars, amv, selections=selections)

    buys = [trade for trade in result.trades if trade.side == "buy"]
    sells = [trade for trade in result.trades if trade.side == "sell"]
    assert len(buys) == len(sells) == 1
    assert buys[0].trade_date == dates[1]
    assert sells[0].trade_date == dates[5]
    assert sells[0].reason == "amv_two_day"


def test_b1_stop_loss_needs_two_closes_and_missing_selection_does_not_reenter() -> None:
    strategy_class = _strategy_class()
    asset = _asset("000006.SZ")
    dates = pd.bdate_range("2024-01-02", periods=8).strftime("%Y%m%d").tolist()
    frame = _flat_bars(dates)
    frame.loc[2:, "close"] = [10.0, 8.9, 8.8, 8.8, 8.8, 8.8]
    frame.loc[2:, "open"] = [10.0, 8.9, 8.8, 8.8, 8.8, 8.8]
    bars = {asset.key: frame}
    selections = {
        "b1": pd.DataFrame({"trade_date": [dates[1]], "code": [asset.code], "score": [2.0]})
    }
    amv = [100.0, 105.0, 105.0, 105.0, 105.0, 105.0, 105.0, 105.0]
    params = {"max_positions": 1, "shadow_exit": False, "white_trim": False}

    result = _run(strategy_class(params), [asset], dates, bars, amv, selections=selections)

    buys = [trade for trade in result.trades if trade.side == "buy"]
    sells = [trade for trade in result.trades if trade.side == "sell"]
    assert len(buys) == len(sells) == 1
    assert sells[0].trade_date == dates[4]
    assert sells[0].reason == "stop_loss"


def test_b1_hold_expiry_is_a_same_close_decision() -> None:
    strategy_class = _strategy_class()
    asset = _asset("000013.SZ")
    dates = pd.bdate_range("2024-01-02", periods=7).strftime("%Y%m%d").tolist()
    selections = {
        "b1": pd.DataFrame({"trade_date": [dates[1]], "code": [asset.code], "score": [2.0]})
    }
    params = {"max_positions": 1, "hold_days": 2, "min_gain": 3.0, "shadow_exit": False, "white_trim": False, "stop_loss": 0.0}
    amv = [100.0, 105.0, *([105.0] * (len(dates) - 2))]

    result = _run(strategy_class(params), [asset], dates, {asset.key: _flat_bars(dates)}, amv, selections=selections)

    sells = [trade for trade in result.trades if trade.side == "sell"]
    assert len(sells) == 1
    assert sells[0].trade_date == dates[3]
    assert sells[0].reason == "hold_3d"


def test_b1_big_volume_drop_rule_requires_volume_and_daily_loss_threshold() -> None:
    strategy_class = _strategy_class()
    asset = _asset("000014.SZ")
    dates = pd.bdate_range("2024-01-02", periods=8).strftime("%Y%m%d").tolist()
    frame = _flat_bars(dates)
    frame.loc[5, ["open", "high", "low", "close", "volume"]] = [9.7, 9.8, 9.6, 9.7, 100_000.0]
    selections = {
        "b1": pd.DataFrame({"trade_date": [dates[1]], "code": [asset.code], "score": [2.0]})
    }
    params = {
        "max_positions": 1,
        "big_vol_mult": 2.0,
        "big_drop": -1.0,
        "shadow_exit": False,
        "white_trim": False,
        "stop_loss": 0.0,
    }
    amv = [100.0, 105.0, *([105.0] * (len(dates) - 2))]

    result = _run(strategy_class(params), [asset], dates, {asset.key: frame}, amv, selections=selections)

    sells = [trade for trade in result.trades if trade.side == "sell"]
    assert len(sells) == 1
    assert sells[0].trade_date == dates[5]
    assert sells[0].reason == "big_drop"


def test_b1_amv_fast_average_trims_each_open_position_once_per_down_cross() -> None:
    strategy_class = _strategy_class()
    asset = _asset("000015.SZ")
    dates = pd.bdate_range("2024-01-02", periods=7).strftime("%Y%m%d").tolist()
    selections = {
        "b1": pd.DataFrame({"trade_date": [dates[1]], "code": [asset.code], "score": [2.0]})
    }
    params = {
        "max_positions": 1,
        "amv_fast_ma": 2,
        "shadow_exit": False,
        "white_trim": False,
        "stop_loss": 0.0,
    }
    amv = [100.0, 106.0, 106.0, 105.0, 104.0, 104.0, 104.0]

    result = _run(strategy_class(params), [asset], dates, {asset.key: _flat_bars(dates)}, amv, selections=selections)

    sells = [trade for trade in result.trades if trade.side == "sell"]
    assert len(sells) == 1
    assert sells[0].trade_date == dates[3]
    assert sells[0].reason == "amv_fast"
    assert sells[0].position_after > 0


@pytest.mark.parametrize(
    ("amv_fast_ma", "amv_exit_mode", "ma_window", "expected_reason"),
    [
        (2, "full", 10, "amv_fast"),
        (0, "trim", 2, "amv_trim"),
    ],
)
def test_b1_amv_half_trim_skips_when_only_one_lot_remains(
    amv_fast_ma: int,
    amv_exit_mode: str,
    ma_window: int,
    expected_reason: str,
) -> None:
    strategy_class = _strategy_class()
    asset = _asset("000017.SZ")
    dates = pd.bdate_range("2024-01-02", periods=9).strftime("%Y%m%d").tolist()
    selections = {
        "b1": pd.DataFrame({"trade_date": [dates[1]], "code": [asset.code], "score": [2.0]})
    }
    params = {
        "max_positions": 1,
        "amv_fast_ma": amv_fast_ma,
        "amv_exit_mode": amv_exit_mode,
        "amv_trim_ma": 2,
        "ma_window": ma_window,
        "shadow_exit": False,
        "white_trim": False,
        "stop_loss": 0.0,
    }
    amv = [100.0, 105.0, 105.0, 104.0, 105.0, 110.5, 110.5, 109.5, 109.5]

    result = _run(
        strategy_class(params),
        [asset],
        dates,
        {asset.key: _flat_bars(dates)},
        amv,
        selections=selections,
        initial_cash=2_000.0,
        execution_policy=_b1_policy(strategy_class(params), fee_schedule=()),
    )

    buys = [trade for trade in result.trades if trade.side == "buy"]
    sells = [trade for trade in result.trades if trade.side == "sell"]
    assert len(buys) == 1
    assert buys[0].quantity == 200.0
    assert len(sells) == 1
    assert sells[0].reason == expected_reason
    assert sells[0].quantity == 100.0
    assert result.payload["open_positions"][0]["quantity"] == 100.0


def test_b1_real_warehouse_vol_and_changed_adjustment_factor_prepare_then_trade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.screener.b1_panel as b1_panel

    strategy_class = _strategy_class()
    asset = _asset("000016.SZ")
    data_dir = tmp_path / "warehouse"
    store = MarketDataStore(data_dir)
    dates = pd.bdate_range("2024-01-02", periods=8).strftime("%Y%m%d").tolist()
    raw = pd.DataFrame(
        {
            "trade_date": dates,
            "open": [20.0, 20.0, 20.0, 10.0, 10.0, 10.0, 10.0, 10.0],
            "high": [20.5, 20.5, 20.5, 10.5, 10.5, 10.5, 10.5, 10.5],
            "low": [19.5, 19.5, 19.5, 9.5, 9.5, 9.5, 9.5, 9.5],
            "close": [20.0, 20.0, 20.0, 10.0, 10.0, 10.0, 10.0, 10.0],
            "vol": [10_000.0] * len(dates),
            "amount": [200_000.0, 200_000.0, 200_000.0, 100_000.0, 100_000.0, 100_000.0, 100_000.0, 100_000.0],
            "adj_factor": [1.0, 1.0, 1.0, 2.0, 2.0, 2.0, 2.0, 2.0],
        }
    )
    store.write_daily_bars(raw, asset_type=AssetType.STOCK, code=asset.code)
    store.write_daily_basic(
        pd.DataFrame(
            {
                "trade_date": dates,
                "ts_code": [asset.code] * len(dates),
                "circ_mv": [1000.0] * len(dates),
                "turnover_rate": [2.0] * len(dates),
            }
        ),
        code=asset.code,
    )
    namechange_path = data_dir / "universe" / "namechange.parquet"
    namechange_path.parent.mkdir(parents=True)
    pd.DataFrame(columns=["ts_code", "name", "start_date", "end_date"]).to_parquet(
        namechange_path, index=False
    )
    captured: list[pd.DataFrame] = []

    def select_fixture(frame: pd.DataFrame, **_params) -> pd.DataFrame:
        captured.append(frame.copy())
        return pd.DataFrame({"trade_date": [dates[1]], "score": [2.0]})

    monkeypatch.setattr(b1_panel, "compute_b1_rows", select_fixture)
    scope = MarketScope(
        assets=[asset],
        start_date=dates[0],
        end_date=dates[-1],
        adjust=AdjustMode.QFQ,
    )
    data = prepare_engine_data(
        DataRequirements(
            universe="all_a",
            price_source="warehouse",
            warmup_bars=0,
            features=("daily_basic", "st_status"),
            selection="b1",
        ),
        scope,
        Settings(paths=PathSettings(data_dir=data_dir)),
    )
    data.series["amv"] = pd.Series(
        [100.0, 105.0, *([105.0] * (len(dates) - 2))],
        index=pd.to_datetime(dates),
        name="amv",
    )

    assert data.bars[asset.key]["volume"].tolist() == raw["vol"].tolist()
    assert data.bars[asset.key]["close"].tolist() == [10.0] * len(dates)
    assert captured[0]["close"].tolist() == data.bars[asset.key]["close"].tolist()

    strategy = strategy_class({"max_positions": 1, "shadow_exit": False, "white_trim": False})
    result = BacktestEngine().run(
        strategy,
        data,
        scope,
        initial_cash=1_000_000.0,
        execution_policy=_b1_policy(strategy),
    )

    buys = [trade for trade in result.trades if trade.side == "buy"]
    assert len(buys) == 1
    assert buys[0].asset == asset
    assert buys[0].trade_date == dates[1]
    assert buys[0].price == pytest.approx(10.0)


def test_b1_mv_filter_uses_declared_feature_and_rejects_out_of_band_candidates() -> None:
    strategy_class = _strategy_class()
    assets = [_asset("000007.SZ"), _asset("000008.SZ"), _asset("000009.SZ")]
    dates = pd.bdate_range("2024-01-02", periods=5).strftime("%Y%m%d").tolist()
    bars = {asset.key: _flat_bars(dates) for asset in assets}
    selections = {
        "b1": pd.DataFrame(
            {"trade_date": [dates[1]] * 3, "code": [asset.code for asset in assets], "score": [30.0, 20.0, 10.0]}
        )
    }
    features = {
        "circ_mv": pd.DataFrame(
            {
                "trade_date": [dates[1]] * 3,
                "asset": [asset.key for asset in assets],
                "code": [asset.code for asset in assets],
                "circ_mv_yi": [50.0, 150.0, 400.0],
            }
        )
    }
    params = {"max_positions": 3, "mv_min": 100.0, "mv_max": 300.0, "shadow_exit": False}
    amv = [100.0, 105.0, 105.0, 105.0, 105.0]

    result = _run(strategy_class(params), assets, dates, bars, amv, selections=selections, features=features)

    buys = [trade for trade in result.trades if trade.side == "buy"]
    assert [trade.asset.code for trade in buys] == [assets[1].code]



def test_b1_mv_filter_requires_current_day_record() -> None:
    strategy_class = _strategy_class()
    asset = _asset("000019.SZ")
    dates = pd.bdate_range("2024-01-02", periods=5).strftime("%Y%m%d").tolist()
    selections = {"b1": pd.DataFrame({"trade_date": [dates[1]], "code": [asset.code], "score": [2.0]})}
    amv = [100.0, 105.0, 105.0, 105.0, 105.0]

    for market_value_date, should_buy in ((dates[0], False), (dates[1], True), (dates[2], False)):
        features = {
            "circ_mv": pd.DataFrame(
                {"trade_date": [market_value_date], "asset": [asset.key], "code": [asset.code], "circ_mv_yi": [150.0]}
            )
        }
        result = _run(
            strategy_class({"max_positions": 1, "mv_min": 100.0, "mv_max": 300.0, "shadow_exit": False}),
            [asset], dates, {asset.key: _flat_bars(dates)}, amv, selections=selections, features=features,
        )
        buys = [trade for trade in result.trades if trade.side == "buy"]
        assert bool(buys) is should_buy


def test_b1_filled_entry_keeps_a_max_position_slot_occupied() -> None:
    strategy_class = _strategy_class()
    first, second, third = (_asset(code) for code in ("000021.SZ", "000022.SZ", "000023.SZ"))
    assets = [first, second, third]
    dates = pd.bdate_range("2024-01-02", periods=6).strftime("%Y%m%d").tolist()
    bars = {asset.key: _flat_bars(dates) for asset in assets}
    selections = {
        "b1": pd.DataFrame(
            {
                "trade_date": [dates[1], dates[2], dates[3]],
                "code": [first.code, second.code, third.code],
                "score": [3.0, 2.0, 1.0],
            }
        )
    }
    amv = [100.0, 105.0, *([105.0] * (len(dates) - 2))]

    result = _run(
        strategy_class({"max_positions": 1, "shadow_exit": False, "white_trim": False, "stop_loss": 0.0}),
        assets, dates, bars, amv, selections=selections,
    )

    buys = [trade for trade in result.trades if trade.side == "buy"]
    assert [(trade.asset, trade.trade_date) for trade in buys] == [(first, dates[1])]
    assert len(result.payload["open_positions"]) == 1
    assert result.payload["open_positions"][0]["asset"] == first.key


def test_b1_close_entry_is_not_replayed_after_volume_block_and_gate_exit() -> None:
    strategy_class = _strategy_class()
    asset = _asset("000024.SZ")
    dates = pd.bdate_range("2024-01-02", periods=5).strftime("%Y%m%d").tolist()
    frame = _flat_bars(dates)
    frame.loc[1, "volume"] = 0.0
    selections = {"b1": pd.DataFrame({"trade_date": [dates[1]], "code": [asset.code], "score": [2.0]})}
    amv = [100.0, 105.0, 100.0, 105.0, 105.0]

    result = _run(
        strategy_class({"max_positions": 1, "shadow_exit": False, "white_trim": False, "stop_loss": 0.0}),
        [asset], dates, {asset.key: frame}, amv, selections=selections,
    )

    assert [trade for trade in result.trades if trade.side == "buy"] == []
    assert result.payload["open_positions"] == []


def test_b1_unfilled_full_exit_keeps_actual_position_slot_occupied() -> None:
    strategy_class = _strategy_class()
    held, candidate = (_asset(code) for code in ("000025.SZ", "000026.SZ"))
    assets = [held, candidate]
    dates = pd.bdate_range("2024-01-02", periods=8).strftime("%Y%m%d").tolist()
    bars = {asset.key: _flat_bars(dates) for asset in assets}
    bars[held.key].loc[3:, "volume"] = 0.0
    selections = {
        "b1": pd.DataFrame(
            {
                "trade_date": [dates[1], dates[6]],
                "code": [held.code, candidate.code],
                "score": [2.0, 2.0],
            }
        )
    }
    params = {
        "max_positions": 1, "hold_days": 2, "min_gain": 3.0, "amv_fast_ma": 0,
        "shadow_exit": False,
        "white_trim": False, "readd_on_signal": False, "stop_loss": 0.0,
    }
    amv = [100.0, 105.0, *([105.0] * (len(dates) - 2))]

    result = _run(
        strategy_class(params), assets, dates, bars, amv, selections=selections, initial_cash=10_000.0,
        execution_policy=_b1_policy(strategy_class(params), fee_schedule=()),
    )

    buys = [trade for trade in result.trades if trade.side == "buy"]
    sells = [trade for trade in result.trades if trade.side == "sell"]
    assert [(trade.asset, trade.trade_date, trade.quantity) for trade in buys] == [(held, dates[1], 1_000.0)]
    assert sells == []
    rejected_exits = [
        order for order in result.payload["orders"]
        if order["side"] == "sell" and order["reason"] == "hold_3d" and order["status"] in {"rejected", "expired"}
    ]
    assert rejected_exits
    assert all(order["tif"] == "DAY" for order in rejected_exits)
    assert len(result.payload["open_positions"]) == 1
    assert result.payload["open_positions"][0]["asset"] == held.key
    assert result.payload["open_positions"][0]["quantity"] == 1_000.0

def test_b1_amv_trim_mode_repeats_half_trims_while_below_trim_average() -> None:
    strategy_class = _strategy_class()
    asset = _asset("000010.SZ")
    dates = pd.bdate_range("2024-01-02", periods=13).strftime("%Y%m%d").tolist()
    bars = {asset.key: _flat_bars(dates)}
    selections = {
        "b1": pd.DataFrame({"trade_date": [dates[1]], "code": [asset.code], "score": [2.0]})
    }
    amv = [100.0, 106.0, 106.0, 106.0, 105.5, 105.0, 104.5, 104.0, 103.5, 103.0, 102.5, 103.0, 103.0]
    params = {
        "max_positions": 1,
        "amv_exit_mode": "trim",
        "amv_trim_ma": 3,
        "shadow_exit": False,
        "white_trim": False,
        "stop_loss": 0.0,
    }

    result = _run(strategy_class(params), [asset], dates, bars, amv, selections=selections)

    sells = [trade for trade in result.trades if trade.side == "sell"]
    assert len(sells) == 2
    assert [trade.trade_date for trade in sells] == [dates[10], dates[11]]
    assert {trade.reason for trade in sells} == {"amv_trim"}
    assert all(trade.position_after > 0 for trade in sells)
    assert result.payload["open_positions"][0]["asset"] == asset.key


def test_b1_white_line_trim_readds_to_its_original_slot_on_next_eligible_day() -> None:
    strategy_class = _strategy_class()
    asset = _asset("000011.SZ")
    dates = pd.bdate_range("2024-01-02", periods=84).strftime("%Y%m%d").tolist()
    close = [*(10.0 + value * (10.0 / 79.0) for value in range(80)), 18.9, 18.8, 18.9, 20.5]
    frame = pd.DataFrame(
        {
            "trade_date": dates,
            "open": close,
            "high": [value + 0.1 for value in close],
            "low": [value - 0.1 for value in close],
            "close": close,
            "volume": [10_000.0] * len(dates),
        }
    )
    frame.loc[82, "open"] = 18.8
    frame.loc[82, "low"] = 18.7
    bars = {asset.key: frame}
    selections = {
        "b1": pd.DataFrame(
            {
                "trade_date": [dates[1], dates[81], dates[82]],
                "code": [asset.code, asset.code, asset.code],
                "score": [2.0, 2.0, 2.0],
            }
        )
    }
    amv = [100.0, 105.0, *([105.0] * (len(dates) - 2))]
    params = {"max_positions": 1, "shadow_exit": False, "stop_loss": 0.0}

    result = _run(strategy_class(params), [asset], dates, bars, amv, selections=selections)

    initial_buys = [trade for trade in result.trades if trade.side == "buy" and trade.reason == "b1_entry"]
    readds = [trade for trade in result.trades if trade.side == "buy" and trade.reason == "b1_readd"]
    trims = [trade for trade in result.trades if trade.side == "sell" and trade.reason == "white_trim"]
    assert len(initial_buys) == len(readds) == len(trims) == 1
    assert trims[0].trade_date == dates[81]
    assert readds[0].trade_date == dates[82]
    assert trims[0].position_after > 0
    assert readds[0].position_after > trims[0].position_after


def test_b1_shadow_bear_rule_trims_two_thirds_same_close_and_marks_residual() -> None:
    strategy_class = _strategy_class()
    asset = _asset("000004.SZ")
    assets = [asset]
    dates = pd.bdate_range("2024-01-02", periods=65).strftime("%Y%m%d").tolist()
    frame = _flat_bars(dates)
    signal_day = dates[1]
    shadow_signal_day = dates[63]
    frame.loc[63, ["open", "high", "low", "close", "volume"]] = [11.3, 12.0, 10.3, 11.2, 50_000.0]
    bars = {asset.key: frame}
    selections = {
        "b1": pd.DataFrame({"trade_date": [signal_day], "code": [asset.code], "score": [2.0]})
    }
    amv = [100.0, 105.0, *([105.0] * (len(dates) - 2))]
    params = {"max_positions": 1, "white_trim": False, "readd_on_signal": False, "hold_days": 999, "stop_loss": 0.0}

    result = _run(strategy_class(params), assets, dates, bars, amv, selections=selections)

    buys = [trade for trade in result.trades if trade.side == "buy"]
    sells = [trade for trade in result.trades if trade.side == "sell"]
    assert len(buys) == len(sells) == 1
    assert buys[0].trade_date == dates[1]
    assert sells[0].trade_date == dates[63]
    assert sells[0].reason == "shadow_bear"
    assert sells[0].quantity / buys[0].quantity == pytest.approx(0.6667, abs=0.004)
    assert sells[0].position_after > 0
    assert result.payload["open_positions"][0]["asset"] == asset.key
    assert result.payload["open_positions"][0]["quantity"] == pytest.approx(sells[0].position_after)
    assert shadow_signal_day == sells[0].trade_date


def test_b1_shadow_bull_waits_for_two_closes_below_ma5_then_trims_one_third() -> None:
    strategy_class = _strategy_class()
    asset = _asset("000012.SZ")
    dates = pd.bdate_range("2024-01-02", periods=67).strftime("%Y%m%d").tolist()
    frame = _flat_bars(dates, close=10.3)
    frame.loc[63, ["open", "high", "low", "close", "volume"]] = [11.3, 12.0, 10.6, 11.4, 50_000.0]
    frame.loc[64:65, ["open", "high", "low", "close"]] = [10.45, 10.55, 10.35, 10.45]
    bars = {asset.key: frame}
    selections = {
        "b1": pd.DataFrame({"trade_date": [dates[1]], "code": [asset.code], "score": [2.0]})
    }
    amv = [100.0, 105.0, *([105.0] * (len(dates) - 2))]
    params = {"max_positions": 1, "white_trim": False, "stop_loss": 0.0, "readd_on_signal": False}

    result = _run(strategy_class(params), [asset], dates, bars, amv, selections=selections)

    buys = [trade for trade in result.trades if trade.side == "buy"]
    sells = [trade for trade in result.trades if trade.side == "sell"]
    assert len(buys) == len(sells) == 1
    assert sells[0].trade_date == dates[65]
    assert sells[0].reason == "shadow_bull_ma5"
    assert sells[0].quantity / buys[0].quantity == pytest.approx(1.0 / 3.0, abs=0.004)
    assert sells[0].position_after > 0


def test_b1_shadow_bull_ma5_trim_uses_remaining_quantity_after_white_trim() -> None:
    strategy_class = _strategy_class()
    asset = _asset("000018.SZ")
    dates = pd.bdate_range("2024-01-02", periods=99).strftime("%Y%m%d").tolist()
    close = [*(10.0 + value * (10.0 / 79.0) for value in range(80)), 18.9, 18.8, 20.5]
    close.extend(20.5 + index * 0.125 for index in range(9))
    close.extend([22.3, 21.65, 21.65, 22.0, 22.0, 22.0, 22.0])
    frame = pd.DataFrame(
        {
            "trade_date": dates,
            "open": close,
            "high": [value + 0.1 for value in close],
            "low": [value - 0.1 for value in close],
            "close": close,
            "volume": [10_000.0] * len(dates),
        }
    )
    frame.loc[82, "open"] = 18.8
    frame.loc[82, "low"] = 18.7
    frame.loc[[93, 94], ["open", "high", "low", "close"]] = [
        [21.3, 21.4, 21.2, 21.3],
        [21.3, 21.4, 21.2, 21.3],
    ]
    shadow_day = 92
    frame.loc[shadow_day, ["open", "high", "low", "close", "volume"]] = [21.7, 23.0, 20.5, 22.3, 50_000.0]
    bars = {asset.key: frame}
    selections = {
        "b1": pd.DataFrame({"trade_date": [dates[1]], "code": [asset.code], "score": [2.0]})
    }
    amv = [100.0, 105.0, *([105.0] * (len(dates) - 2))]
    params = {
        "max_positions": 1,
        "shadow_exit": True,
        "stop_loss": 0.0,
    }

    result = _run(
        strategy_class(params),
        [asset],
        dates,
        bars,
        amv,
        selections=selections,
        initial_cash=9_500.0,
        execution_policy=_b1_policy(strategy_class(params), fee_schedule=()),
    )

    buys = [trade for trade in result.trades if trade.side == "buy"]
    sells = [trade for trade in result.trades if trade.side == "sell"]
    white = next(trade for trade in sells if trade.reason == "white_trim")
    shadow = next(trade for trade in sells if trade.reason == "shadow_bull_ma5")
    assert buys[0].quantity == 900.0
    assert white.quantity == 300.0
    assert shadow.quantity == 200.0


def test_b1_validates_amv_timing_and_rejects_absolute_paths() -> None:
    strategy_class = _strategy_class()

    with pytest.raises(ValueError, match="amv_exit_timing must be 'open' or 'close'"):
        strategy_class({"amv_exit_timing": "same_close"})
    with pytest.raises(ValueError, match="amv_crash_same_day must be a boolean"):
        strategy_class({"amv_crash_same_day": "yes"})
    with pytest.raises(ValueError, match="amv_path.*portable"):
        strategy_class({"amv_path": "/server/private/amv_partial.npy"})


def test_b1_execution_environment_is_explicit_and_cost_fields_are_not_strategy_params() -> None:
    strategy_class = _strategy_class()
    strategy = strategy_class()
    with pytest.raises(ValueError, match="unsupported B1 v5 parameters"):
        strategy_class({"cost_model": "flat", "cost_bps": 2.0})

    policy = _b1_policy(strategy, commission_bps=2.0, fee_schedule=())
    assert policy.fee_schedule == ()
    assert policy.cost.commission_bps == 2.0
    assert policy.cost.min_commission == 0
    assert policy.cost.stamp_duty_bps == 0
    assert policy.cost.slippage_bps == 0


def test_b1_fast_same_close_and_trim_next_close_sales_both_remain_scheduled() -> None:
    strategy = _strategy_class()(
        {
            "amv_fast_ma": 2, "amv_exit_mode": "trim", "amv_trim_ma": 3,
            "ma_window": 10, "amv_stop": -10.0, "two_day_exit": 0.0,
            "shadow_exit": False, "white_trim": False, "stop_loss": 0.0,
        }
    )
    asset = _asset("000096.SZ")
    dates = pd.bdate_range("2024-01-02", periods=12).strftime("%Y%m%d").tolist()
    bars = {asset.key: _flat_bars(dates)}
    amv = [100.0] * 8 + [101.0, 100.5, 100.0, 100.0]
    position = PositionView(asset.key, "main", 900.0, 900.0, 10.0, 10.0, dates[0], 10.0, 10.0)
    strategy.on_fill(
        _RecordingContext(dates[0], bars, amv),
        FillView(asset.key, "main", "buy", dates[0], 10.0, 900.0, 0.0, "fixture", 900.0),
    )
    ctx = _RecordingContext(dates[10], bars, amv, [position])

    strategy.on_close(ctx)

    sells = [command for command in ctx.commands if command["kind"] == "sell"]
    assert [(item["reason"], item["quantity"], item["timing"], item["tif"]) for item in sells] == [
        ("amv_fast", 400.0, "same_close", "DAY"),
        ("amv_trim", 200.0, "next_close", "DAY"),
    ]
    fast, trim = sells
    strategy.on_order(ctx, _order_view(
        ctx, order_id=fast["order_id"], asset=asset.key, side="sell",
        reason="amv_fast", status="filled", filled=400.0,
    ))
    strategy.on_fill(
        ctx,
        FillView(
            asset.key, "main", "sell", dates[10], 10.0, 400.0, 0.0,
            "amv_fast", 500.0, order_id=fast["order_id"],
            event_time=EventTime(dates[10], "close", 2),
        ),
    )
    next_ctx = _RecordingContext(dates[11], bars, amv, [
        PositionView(asset.key, "main", 500.0, 500.0, 10.0, 10.0, dates[0], 10.0, 10.0)
    ])
    strategy.on_order(next_ctx, _order_view(
        next_ctx, order_id=trim["order_id"], asset=asset.key, side="sell",
        reason="amv_trim", status="accepted", timing="next_close",
    ))

    strategy.on_close(next_ctx)

    assert not [command for command in next_ctx.commands if command["kind"] in {"sell", "cancel_order"}]


def test_b1_full_exit_replaces_pending_amv_trim_after_cancel_request() -> None:
    strategy = _strategy_class()(
        {
            "amv_exit_mode": "trim",
            "amv_fast_ma": 0,
            "amv_trim_ma": 3,
            "ma_window": 10,
            "amv_stop": -2.3,
            "two_day_exit": 0.0,
            "shadow_exit": False,
            "white_trim": False,
            "stop_loss": 0.0,
        }
    )
    asset = _asset("000097.SZ")
    dates = pd.bdate_range("2024-01-02", periods=12).strftime("%Y%m%d").tolist()
    bars = {asset.key: _flat_bars(dates)}
    amv = [100.0] * 8 + [101.0, 100.0, 97.0, 97.0]
    position = PositionView(asset.key, "main", 900.0, 900.0, 10.0, 10.0, dates[0], 10.0, 10.0)
    strategy.on_fill(
        _RecordingContext(dates[0], bars, amv),
        FillView(asset.key, "main", "buy", dates[0], 10.0, 900.0, 0.0, "fixture", 900.0),
    )
    first_ctx = _RecordingContext(dates[9], bars, amv, [position])

    strategy.on_close(first_ctx)

    partial = next(command for command in first_ctx.commands if command["kind"] == "sell")
    assert partial["reason"] == "amv_trim"
    assert partial["timing"] == "next_close"
    second_ctx = _RecordingContext(dates[10], bars, amv, [position])

    strategy.on_close(second_ctx)

    assert {"kind": "cancel_order", "order_id": partial["order_id"]} in second_ctx.commands
    full_exits = [command for command in second_ctx.commands if command["kind"] == "sell"]
    assert len(full_exits) == 1
    assert full_exits[0]["reason"] == "amv_stop"
    assert full_exits[0]["timing"] == "next_close"
    assert full_exits[0]["tif"] == "DAY"

