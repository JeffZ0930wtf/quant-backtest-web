from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
from pandas.testing import assert_series_equal

from app.backtest.account import PositionView
from app.backtest.context import StrategyContext
from app.market.scope import AssetRef, AssetType
from app.backtest.indicators import EWMMean, PctChange, RollingMax, RollingMean


_ROOT = Path(__file__).resolve().parents[1]


def _b1_strategy_class():
    path = _ROOT / "strategies" / "b1-gate-v5.py"
    spec = importlib.util.spec_from_file_location("qbw_incremental_b1", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load B1 strategy source: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.B1GateV5DecisionStrategy


def test_incremental_rolling_mean_matches_pandas_with_exact_values_and_nans() -> None:
    values = [1e16, 1.0, -1e16, 4.0, 5.0, np.nan, np.inf, -np.inf, -0.0, 8.0, 8.0, 8.0]
    expected = pd.Series(values).rolling(4, min_periods=3).mean()
    stream = RollingMean(4, min_periods=3)

    actual = pd.Series([stream.update(value) for value in values])

    assert_series_equal(actual, expected, check_exact=True)


def test_incremental_rolling_max_matches_pandas_with_nans_and_repeated_values() -> None:
    values = [np.nan, 3.0, 3.0, -1.0, np.nan, np.inf, -np.inf, 7.0, 2.0, 2.0, 0.0]
    expected = pd.Series(values).rolling(3, min_periods=2).max()
    stream = RollingMax(3, min_periods=2)

    actual = pd.Series([stream.update(value) for value in values])

    assert_series_equal(actual, expected, check_exact=True)


def test_incremental_ewm_matches_pandas_across_missing_values_and_chunks() -> None:
    values = [np.nan, 1.0, 2.0, np.nan, np.inf, -np.inf, np.nan, 3.0, 3.0, 7.0, -2.0]
    expected = pd.Series(values).ewm(span=10, adjust=False).mean()
    stream = EWMMean(span=10)
    actual_values: list[float] = []

    for chunk in (values[:2], values[2:5], values[5:]):
        actual_values.extend(stream.update(value) for value in chunk)

    assert_series_equal(pd.Series(actual_values), expected, check_exact=True)


def test_incremental_pct_change_uses_pandas_pad_semantics() -> None:
    values = [np.nan, 10.0, np.nan, 12.0, np.nan, 9.0]
    stream = PctChange()

    actual = [stream.update(value) for value in values]

    np.testing.assert_array_equal(
        np.asarray(actual),
        np.asarray([np.nan, np.nan, 0.0, 12.0 / 10.0 - 1.0, 0.0, 9.0 / 12.0 - 1.0]),
    )


class _IndicatorContext:
    def __init__(self, trade_date: str, bars: dict[str, pd.DataFrame], asset_key: str, *, position: bool):
        self.trade_date = trade_date
        self.phase = "close"
        self._bars = bars
        self._asset_key = asset_key
        self._position = position
        self.calls: list[tuple[str | None, int]] = []
        self._visible_dates = pd.to_datetime(
            bars[asset_key].loc[bars[asset_key]["trade_date"] <= trade_date, "trade_date"]
        )
        self.commands: list[tuple[str, object]] = []

    def histories(self, assets, bars=None):
        return {key: self.history(key, bars) for key in assets}

    def history(self, asset, bars=None, *, after=None):
        key = asset.key if isinstance(asset, AssetRef) else str(asset)
        frame = self._bars[key]
        visible = frame.loc[frame["trade_date"].astype(str) <= self.trade_date]
        if after is not None:
            visible = visible.loc[visible["trade_date"].astype(str) > str(after)]
        if bars is not None:
            visible = visible.tail(bars)
        self.calls.append((after, len(visible)))
        return visible.copy()

    def series(self, name, bars=None):
        assert name == "amv"
        result = pd.Series(
            np.full(len(self._visible_dates), 100.0),
            index=self._visible_dates,
            name="amv",
        )
        return result.iloc[-bars:] if bars is not None else result

    def selection(self, name="b1", as_of=None):
        assert name == "b1"
        return [{"trade_date": self.trade_date, "code": "000001.SZ", "score": 1.0}]

    def feature(self, name, asset=None):
        return None

    def positions(self, book_id=None):
        if not self._position:
            return ()
        return (
            PositionView(self._asset_key, "main", 100.0, 100.0, 10.0, 10.0, "20200101", 10.0, 10.0),
        )

    def normalize_quantity(self, quantity, **kwargs):
        return 0.0

    def __getattr__(self, name):
        if name in {"cancel_order", "cancel", "buy", "sell"}:
            return lambda *args, **kwargs: self.commands.append((name, args or kwargs))
        raise AttributeError(name)


def _flat_bars(dates: list[str]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "trade_date": dates,
            "open": np.full(len(dates), 10.0),
            "high": np.full(len(dates), 10.1),
            "low": np.full(len(dates), 9.9),
            "close": np.full(len(dates), 10.0),
            "volume": np.full(len(dates), 10_000.0),
        }
    )


def test_b1_candidates_read_only_two_bars_per_requested_asset() -> None:
    strategy = _b1_strategy_class()()
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    dates = pd.bdate_range("2024-01-01", periods=130).strftime("%Y%m%d").tolist()
    bars = {asset.key: _flat_bars(dates)}

    contexts = [_IndicatorContext(dates[index], bars, asset.key, position=False) for index in (124, 125, 128)]
    selected = [strategy.select_candidates(context) for context in contexts]

    assert all(rows and rows[0]["asset"] == asset.key for rows in selected)
    assert [context.calls for context in contexts] == [[(None, 2)], [(None, 2)], [(None, 2)]]


def test_b1_candidate_finds_previous_valid_close_only_when_tail_is_missing() -> None:
    strategy = _b1_strategy_class()()
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    dates = pd.bdate_range("2024-01-01", periods=4).strftime("%Y%m%d").tolist()
    frame = _flat_bars(dates)
    frame.loc[2, "close"] = np.nan
    bars = {asset.key: frame}
    context = _IndicatorContext(dates[3], bars, asset.key, position=False)

    selected = strategy.select_candidates(context)

    assert selected and selected[0]["asset"] == asset.key
    assert context.calls == [(None, 2), (None, 4)]


def test_strategy_context_forwards_exclusive_history_lower_bound() -> None:
    class Engine:
        strategy = SimpleNamespace(params={})

        def __init__(self):
            self.calls = []

        def _context_history(self, asset, cutoff, bars, *, after=None):
            self.calls.append((asset, cutoff, bars, after))
            return pd.DataFrame({"trade_date": ["20240103"]})

    engine = Engine()
    context = StrategyContext(engine, "20240104", "20240104", "close")

    history = context.history("stock:000001.SZ", bars=4, after="20240102")

    assert engine.calls == [("stock:000001.SZ", "20240104", 4, "20240102")]
    assert history["trade_date"].tolist() == ["20240103"]


def test_b1_position_history_reads_only_new_rows_after_initial_indicator_state() -> None:
    strategy = _b1_strategy_class()()
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    dates = pd.bdate_range("2024-01-01", periods=130).strftime("%Y%m%d").tolist()
    bars = {asset.key: _flat_bars(dates)}
    contexts = [
        _IndicatorContext(dates[index], bars, asset.key, position=True)
        for index in (124, 125, 128)
    ]

    for context in contexts:
        strategy.on_bar(context)

    assert contexts[0].calls == [(None, 125)]
    assert contexts[1].calls == [(dates[124], 1)]
    assert contexts[2].calls == [(dates[125], 3)]


def test_b1_incremental_position_indicators_match_full_pandas_recipe_across_chunks() -> None:
    strategy_class = _b1_strategy_class()
    module = sys.modules[strategy_class.__module__]
    dates = pd.bdate_range("2024-01-01", periods=132).strftime("%Y%m%d").tolist()
    close = 10.0 + np.arange(len(dates), dtype=float) / 100.0
    close[[7, 8, 51, 99]] = np.nan
    volume = 1_000.0 + np.arange(len(dates), dtype=float) * 7.0
    volume[[12, 67]] = np.nan
    high = close + 0.5
    high[82] = np.nan
    history = pd.DataFrame(
        {
            "trade_date": dates,
            "open": close - 0.1,
            "high": high,
            "low": close - 0.5,
            "close": close,
            "volume": volume,
        }
    )

    state = module._PositionIndicatorState()
    observed: list[dict[str, object]] = []
    for start, end in ((0, 37), (37, 91), (91, len(history))):
        for index in range(start, end):
            state.advance(history.iloc[index : index + 1])
            assert state.latest_row is not None
            observed.append(dict(state.latest_row))

    numeric_close = pd.to_numeric(history["close"], errors="coerce")
    numeric_volume = pd.to_numeric(history["volume"], errors="coerce")
    expected_white = numeric_close.ewm(span=10, adjust=False).mean().ewm(span=10, adjust=False).mean()
    expected_yellow = (
        numeric_close.rolling(5, min_periods=5).mean()
        + numeric_close.rolling(10, min_periods=10).mean()
        + numeric_close.rolling(20, min_periods=20).mean()
        + numeric_close.rolling(60, min_periods=60).mean()
    ) / 4.0
    filled_close = numeric_close.ffill()
    expected_pct = (filled_close / filled_close.shift(1) - 1.0) * 100.0
    expected = pd.DataFrame(
        {
            "ma5": numeric_close.rolling(5, min_periods=5).mean(),
            "yellow": expected_yellow,
            "white": expected_white,
            "volume_ma5": numeric_volume.rolling(5, min_periods=5).mean(),
            "volume_ma20": numeric_volume.rolling(20, min_periods=20).mean(),
            "high60": pd.to_numeric(history["high"], errors="coerce").rolling(60, min_periods=60).max(),
            "pct": expected_pct,
        }
    )
    actual = pd.DataFrame(observed).loc[:, expected.columns]
    pd.testing.assert_frame_equal(actual, expected, check_exact=True)


def test_b1_candidate_filters_non_numeric_price_and_volume_values() -> None:
    strategy = _b1_strategy_class()()
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    dates = ["20240102", "20240103"]

    for column in ("close", "volume"):
        frame = _flat_bars(dates)
        frame[column] = frame[column].astype(object)
        frame.loc[1, column] = "invalid"
        context = _IndicatorContext(dates[-1], {asset.key: frame}, asset.key, position=False)

        assert strategy.select_candidates(context) == []


def test_b1_releases_position_indicator_state_after_full_sell_fill() -> None:
    strategy = _b1_strategy_class()()
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")

    strategy._position_indicators[asset.key] = object()
    strategy.on_fill(
        None,
        SimpleNamespace(
            order_id="sell-1",
            asset=asset.key,
            side="sell",
            position_after=0.0,
            trade_date="20240102",
        ),
    )

    assert asset.key not in strategy._position_indicators
