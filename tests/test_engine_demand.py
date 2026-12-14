from __future__ import annotations

from collections.abc import Sequence

import pandas as pd
import pytest

import app.backtest.engine as engine_module
from app.backtest.costs import TradeCost
from app.backtest.data import DataRequirements, EngineData
from app.backtest.engine import BacktestEngine, _previous_global_date
from app.backtest.orders import ExecutionPolicy, Order
from app.backtest.strategy import DecisionStrategy
from app.market.scope import AssetRef, MarketScope


ASSET_A = "etf:510300.SH"
ASSET_B = "etf:510500.SH"
ASSET_C = "etf:159915.SZ"


class _NoIterDates(Sequence[str]):
    def __init__(self, values: list[str]) -> None:
        self.values = values

    def __len__(self) -> int:
        return len(self.values)

    def __getitem__(self, index: int | slice):
        return self.values[index]

    def __iter__(self):
        raise AssertionError("previous-date lookup must use indexed search")


def test_previous_global_date_uses_indexed_lookup() -> None:
    dates = _NoIterDates([f"{i:08d}" for i in range(10_000)])

    assert _previous_global_date(dates, "00005000") == "00004999"


def _bar_rows(*rows: tuple[str, float | None, float | None]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "trade_date": date,
                "open": open_price,
                "high": open_price,
                "low": open_price,
                "close": close_price,
                "volume": 1000,
            }
            for date, open_price, close_price in rows
        ]
    )


def _initialized_engine(
    frames: dict[str, pd.DataFrame],
    features: dict[str, pd.DataFrame] | None = None,
) -> BacktestEngine:
    assets = tuple(frames)

    class Noop(DecisionStrategy):
        def requirements(self) -> DataRequirements:
            return DataRequirements(assets=assets, warmup_bars=100)

    strategy = Noop()
    scope = MarketScope(
        assets=[AssetRef.parse(asset) for asset in assets],
        start_date="20260102",
        end_date="20260105",
    )
    data = EngineData(bars=frames, series={}, features=features or {}, selections={}, provenance={})
    policy = ExecutionPolicy(
        cost=TradeCost(
            commission_bps=0,
            min_commission=0,
            stamp_duty_bps=0,
            slippage_bps=0,
            lot_size=1,
            allow_fractional=True,
        )
    )
    engine = BacktestEngine()
    engine._initialize(strategy, data, scope, DataRequirements(assets=assets, warmup_bars=100), 1000, policy)
    return engine


def test_history_after_is_exclusive_and_bars_applies_after_filter() -> None:
    engine = _initialized_engine(
        {
            ASSET_A: _bar_rows(
                ("20251230", 7.0, 7.5),
                ("20260101", 8.0, 8.5),
                ("20260102", 9.0, 9.5),
                ("20260105", 10.0, 10.5),
            )
        }
    )

    result = engine._context_history(ASSET_A, "20260105", 1, after="20260101")

    assert result["trade_date"].tolist() == ["20260105"]
    assert list(result.columns) == ["trade_date", "open", "high", "low", "close", "volume"]
    assert result.index.equals(pd.RangeIndex(1))
    assert result["open"].dtype == "float64"

    result.loc[0, "close"] = -999.0
    again = engine._context_history(ASSET_A, "20260105", 1, after="20260101")
    assert again.loc[0, "close"] == 10.5
    assert engine._row(ASSET_A, "20260105")["close"] == 10.5


def test_history_after_cutoff_returns_typed_shape_without_future_rows() -> None:
    engine = _initialized_engine(
        {ASSET_A: _bar_rows(("20260101", 7.0, 7.5), ("20260102", 8.0, 8.5))}
    )

    result = engine._context_history(ASSET_A, "20260102", None, after="20260102")

    assert result.empty
    assert list(result.columns) == ["trade_date", "open", "high", "low", "close", "volume"]
    assert result.index.equals(pd.RangeIndex(0))


def test_start_order_callback_retains_warmup_cutoff_and_history() -> None:
    engine = _initialized_engine(
        {
            ASSET_A: _bar_rows(
                ("20260101", 7.0, 7.5),
                ("20260102", 8.0, 8.5),
                ("20260105", 9.0, 9.5),
            )
        }
    )
    observed: list[tuple[str | None, list[str]]] = []
    engine.strategy.on_order = lambda ctx, _order: observed.append(
        (ctx.as_of, ctx.history(ASSET_A)["trade_date"].tolist())
    )
    engine._phase = "start"
    record = engine._create_order_record(
        Order(ASSET_A, "buy", quantity=1.0, timing="next_open"),
        1,
        eligible_index=0,
        eligible_phase="open",
    )

    engine._dispatch_order_update(record, record.view())

    assert observed == [("20260101", ["20260101"])]


def test_last_close_index_builds_incrementally_on_first_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = _initialized_engine(
        {
            ASSET_A: _bar_rows(
                ("20260101", 7.0, 7.5),
                ("20260102", 8.0, None),
                ("20260105", 9.0, 9.5),
            )
        }
    )

    parsed: list[object] = []
    original = engine_module._number

    def count_parse(value):
        parsed.append(value)
        return original(value)

    assert engine._close_indexes == {}
    monkeypatch.setattr(engine_module, "_number", count_parse)
    assert engine._last_close(ASSET_A, "20260103") == 7.5
    assert len(parsed) == 2
    assert engine._last_close(ASSET_A, "20260103") == 7.5
    assert len(parsed) == 2
    assert engine._last_close(ASSET_A, "20260105") == 9.5
    assert len(parsed) == 3


def test_open_session_loads_only_held_and_order_assets_then_strategy_demand(monkeypatch: pytest.MonkeyPatch) -> None:
    frames = {
        asset: _bar_rows(("20260102", 10.0, 11.0), ("20260105", 12.0, 13.0))
        for asset in (ASSET_A, ASSET_B, ASSET_C)
    }
    engine = _initialized_engine(frames)
    engine.account.buy(engine.assets[ASSET_A], "main", "20260101", 5.0, 1.0, 0.0)
    engine._phase = "open"
    engine._current_trade_date = "20260102"
    engine._create_order_record(
        Order(ASSET_B, "buy", quantity=1.0, timing="next_open"),
        1,
        eligible_index=0,
        eligible_phase="open",
    )
    loaded: list[str] = []
    original = engine._execution_open

    def record_open(asset: str, trade_date: str):
        loaded.append(asset)
        return original(asset, trade_date)

    monkeypatch.setattr(engine, "_execution_open", record_open)
    engine._begin_market_session("20260102")

    assert set(loaded) == {ASSET_A, ASSET_B}
    assert engine._context_price(ASSET_C) == 10.0
    assert loaded.count(ASSET_C) == 1


def test_close_publish_reads_only_held_assets(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = _initialized_engine(
        {
            asset: _bar_rows(("20260102", 10.0, 11.0), ("20260105", 12.0, 13.0))
            for asset in (ASSET_A, ASSET_B, ASSET_C)
        }
    )
    engine.account.buy(engine.assets[ASSET_B], "main", "20260101", 5.0, 1.0, 0.0)
    loaded: list[str] = []
    original = engine._row

    def record_row(asset: str, trade_date: str):
        loaded.append(asset)
        return original(asset, trade_date)

    monkeypatch.setattr(engine, "_row", record_row)
    engine._publish_close("20260102")

    assert loaded == [ASSET_B]
    assert engine.account.position_record(ASSET_B, "main").last_price == 11.0


def test_close_price_falls_back_to_open_when_close_and_prior_close_are_missing() -> None:
    engine = _initialized_engine({ASSET_A: _bar_rows(("20260102", 10.0, None))})
    engine._phase = "open"
    engine._current_trade_date = "20260102"
    engine._begin_market_session("20260102")
    assert engine._context_price(ASSET_A) == 10.0

    engine._phase = "close"
    engine._publish_close("20260102")

    assert engine._context_price(ASSET_A) == 10.0


def test_bar_rows_materialize_only_after_asset_date_is_requested() -> None:
    engine = _initialized_engine(
        {
            ASSET_A: _bar_rows(("20260102", 10.0, 11.0)),
            ASSET_B: _bar_rows(("20260102", 20.0, 21.0)),
        }
    )

    assert engine.frames[ASSET_A].row_cache == {}
    assert engine.frames[ASSET_B].row_cache == {}
    assert engine._row(ASSET_A, "20260102")["close"] == 11.0
    assert engine.frames[ASSET_A].row_cache.keys() == {"20260102"}
    assert engine.frames[ASSET_B].row_cache == {}


def test_feature_snapshots_are_copied_up_front_and_indexed_on_first_read() -> None:
    source = pd.DataFrame(
        [
            {"trade_date": "20260101", "asset": ASSET_A, "value": 1.0},
            {"trade_date": "20260102", "asset": ASSET_A, "value": 2.0},
        ]
    )
    engine = _initialized_engine(
        {ASSET_A: _bar_rows(("20260102", 10.0, 11.0))},
        features={"signal": source},
    )

    snapshot = engine._feature_snapshots["signal"]
    assert engine._feature_indexes == {}
    source.loc[0, "value"] = 999.0
    assert engine._context_feature("signal", ASSET_A, "20260101")["value"] == 1.0
    assert engine._feature_indexes["signal"].frame is snapshot
