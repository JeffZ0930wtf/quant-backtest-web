"""Regression coverage for lazy daily bars and the strategy's visible window."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from app.backtest.data import BarRequest
from app.backtest.engine import BacktestEngine, _Frame
from app.backtest.indicators import PctChange, RollingMean
from app.data.storage.duckdb_market_data import _apply_adjustment
from app.market import strategy_inputs
from app.market.input_providers.warehouse import PinnedFile, WarehouseBars
from app.market.scope import AdjustMode, AssetRef, MarketScope


DATES = ("20240102", "20240103", "20240105", "20240108")
STOCK = AssetRef.parse("stock:000001.SZ")


def _feed(tmp_path, frame, adjust="none"):
    path = tmp_path / "bars.parquet"
    frame.to_parquet(path, index=False)
    scope = MarketScope(assets=[STOCK], start_date=DATES[2], end_date=DATES[2], adjust=adjust)
    feed = WarehouseBars({STOCK.key: PinnedFile.pin(path)}, scope, BarRequest(("volume", "close"), 1))
    feed.calendars(lambda _: None)
    return feed


def _bars():
    return pd.DataFrame({"trade_date": DATES, "close": [5., 7., 11., 13.], "open": 5.,
                         "high": 15., "low": 4., "vol": [10., 11., 12., 13.],
                         "adj_factor": [1., np.nan, 2., 50.]})


@pytest.mark.parametrize("both", [False, True])
def test_canonical_volume_alias_skips_repeated_date_cleanup(tmp_path, monkeypatch, both):
    bars = _bars()
    if both:
        bars["volume"] = 42.
    feed = _feed(tmp_path, bars, "qfq")
    monkeypatch.setattr(strategy_inputs, "_normalize_bars",
                        lambda *_: pytest.fail("already validated canonical bars were normalized again"))
    frame = feed._read(STOCK.key)
    assert "vol" not in frame
    assert frame.volume.tolist() == ([42., 42.] if both else [11., 12.])
    assert frame.close.tolist() == [3.5, 11.]
    assert frame.raw_close.tolist() == [7., 11.]


def test_noncanonical_bars_still_normalize_dates_and_strings(tmp_path):
    bars = _bars().iloc[::-1].copy()
    bars["vol"] = bars.vol.astype(str)
    frame = _feed(tmp_path, bars)._read(STOCK.key)
    assert frame.trade_date.tolist() == list(DATES[1:3])
    assert frame.volume.tolist() == [11., 12.]


@pytest.mark.parametrize("mode", [AdjustMode.QFQ, AdjustMode.HFQ])
@pytest.mark.parametrize("factors", [None, [np.nan] * 4, [np.nan, 2., np.nan, 3.],
                                      [1., 2., 3., 0.], [1., 2., 3., np.inf]])
def test_adjusted_bars_exact_anchor_and_no_shared_data(mode, factors):
    source = _bars().set_index("trade_date").rename(columns={"vol": "volume"})
    if factors is None:
        source = source.drop(columns="adj_factor")
    else:
        source["adj_factor"] = factors
    original = source.copy()
    scale = pd.Series(factors if factors is not None else [1.] * 4, index=source.index).ffill().bfill().fillna(1.)
    last = scale.iloc[-1]
    anchor = last if mode == AdjustMode.QFQ and np.isfinite(last) and last != 0 else 1.
    expected = source[["close", "open", "volume"]].copy()
    for key in ("close", "open"):
        expected[key] = expected[key] * scale / anchor
    expected["raw_close"] = source.close
    adjusted = _apply_adjustment(source, mode, requested_fields=["open", "volume"])
    pd.testing.assert_frame_equal(adjusted, expected, check_exact=True)
    adjusted.iloc[0, :] = -1
    pd.testing.assert_frame_equal(source, original)


def test_adjustment_does_not_clone_unrequested_frame(monkeypatch):
    frame = _bars()
    monkeypatch.setattr(frame, "copy", lambda **_: pytest.fail("full input copied before projection"))
    result = _apply_adjustment(frame, AdjustMode.QFQ, requested_fields=["open"])
    assert list(result) == ["close", "open", "raw_close"]


def test_numeric_indicator_updates_avoid_numpy_dispatch(monkeypatch):
    mean, pct = RollingMean(2), PctChange()
    with monkeypatch.context() as patch:
        patch.setattr(np, "signbit", lambda *_: pytest.fail("scalar sign dispatched to NumPy"))
        patch.setattr(np, "errstate", lambda **_: pytest.fail("scalar ratio entered NumPy error context"))
        means = [mean.update(x) for x in (-1., 3., 5.)]
        rates = [pct.update(x) for x in (1., 2., 3.)]
    assert means[1:] == [1., 4.]
    assert rates[1:] == [1., 0.5]


@pytest.mark.parametrize("zero", [0., -0.])
def test_pct_change_keeps_ieee_zero_behavior(zero):
    pct = PctChange()
    assert np.isnan(pct.update(zero))
    assert np.isnan(pct.update(zero))
    assert pct.update(1.) == np.copysign(np.inf, zero)


def test_history_builds_isolated_windows_from_only_declared_columns(monkeypatch):
    bars = _bars().rename(columns={"vol": "volume"})
    bars["volume"] = pd.array([1, pd.NA, 3, 4], dtype="Int64")
    frame = _Frame(DATES, bars, tuple(bars.columns))
    engine = BacktestEngine()
    engine._progress = None
    engine.assets = {STOCK.key: STOCK}
    engine.frames = {STOCK.key: frame}
    engine.data = SimpleNamespace(bar_source=None)
    engine.requirements = SimpleNamespace(bars=BarRequest(("volume", "close"), 1))
    expected = bars.iloc[1:3][["trade_date", "volume", "close"]].reset_index(drop=True)
    with monkeypatch.context() as patch:
        patch.setattr(pd.DataFrame, "reset_index", lambda *_a, **_kw: pytest.fail("window reindexed twice"))
        actual = engine._context_history(STOCK, DATES[2], 2, after=DATES[0])
    pd.testing.assert_frame_equal(actual, expected)
    actual.iloc[1] = ["changed", -1, -1.]
    pd.testing.assert_frame_equal(engine._context_history(STOCK, DATES[2], 2), expected)
    assert engine._context_history(STOCK, DATES[2], 0).empty


def test_concurrent_adjustments_use_independent_anchors():
    source = _bars()
    def convert(n):
        result = _apply_adjustment(source.iloc[:n], AdjustMode.QFQ)
        result.loc[0, "vol"] = -n
        return result.close.iloc[0]

    with ThreadPoolExecutor(max_workers=4) as pool:
        values = list(pool.map(convert, [3, 4] * 8))
    assert values == [2.5, 0.1] * 8
    assert source.vol.iloc[0] == 10.
