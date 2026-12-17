"""Data declarations, visibility boundaries and lazy access through a real engine run."""
from __future__ import annotations

import pandas as pd
import pytest

from app.backtest.costs import TradeCost
from app.backtest.data import BarRequest, DataRequirements, FeatureRequest, FinancialRequest
from app.backtest.engine import BacktestEngine
from app.backtest.orders import ExecutionPolicy
from app.backtest.strategy import DecisionStrategy
from app.core.config import PathSettings, Settings
from app.data.storage.parquet_store import MarketDataStore
from app.market.scope import AssetRef, MarketScope
from app.market.strategy_inputs import prepare_engine_data


A, B, C = (AssetRef.parse(f"stock:00000{i}.SZ") for i in (1, 2, 3))
DATES = ["20240103", "20240104", "20240105", "20240108", "20240109"]


def warehouse(root):
    store = MarketDataStore(root)
    for asset in (A, B, C):
        prices = pd.DataFrame({
            "trade_date": DATES, "open": 10., "close": [10., 11., 12., 13., 14.],
            "high": 15., "low": 9., "volume": 200., "amount": 123456.,
            "adj_factor": [1., 1., 2., 2., 3.],
        })
        if asset == B:
            prices = prices.drop(index=[2])  # Suspended on Friday.
        store.write_daily_bars(prices, asset_type=asset.asset_type, code=asset.code)
    return store


def scope():
    return MarketScope(assets=[A, B, C], start_date=DATES[2], end_date=DATES[3], adjust="qfq")


def run(tmp_path, strategy):
    settings = Settings(paths=PathSettings(data_dir=tmp_path))
    data = prepare_engine_data(strategy.requirements(), scope(), settings)
    engine = BacktestEngine()
    engine.run(strategy, data, scope(), initial_cash=10000., execution_policy=ExecutionPolicy(cost=TradeCost()))
    return engine


def test_calendar_preserves_universe_but_only_reads_requested_prices(tmp_path, monkeypatch):
    from app.market.input_providers.warehouse import WarehouseBars

    warehouse(tmp_path)
    seen = []
    original = WarehouseBars._read

    def observe(self, key):
        seen.append(key)
        return original(self, key)

    monkeypatch.setattr(WarehouseBars, "_read", observe)

    class Probe(DecisionStrategy):
        def requirements(self):
            return DataRequirements(universe="all_a", bars=BarRequest(("close",), lookback=1))

        def on_start(self, ctx):
            assert not seen
            assert ctx.history(B).trade_date.tolist() == [DATES[1]]

        def on_open(self, ctx):
            assert ctx.histories([B, A, A], bars=1)[B.key].trade_date.tolist() == [DATES[1]]

        def on_close(self, ctx):
            frames = ctx.histories([B, A, A], bars=2)
            assert list(frames) == [B.key, A.key]
            assert list(frames[A.key]) == ["trade_date", "close"]
            assert frames[A.key].close.iloc[-1] == (12. if ctx.trade_date == DATES[2] else 13.)
            frames[A.key].iloc[-1, 1] = -1
            assert ctx.history(A, 1).close.iloc[-1] == (12. if ctx.trade_date == DATES[2] else 13.)

    engine = run(tmp_path, Probe())
    assert engine.dates == DATES[2:4]
    assert list(engine.data.bars[C.key].columns) == ["trade_date"]
    assert seen == [B.key, A.key]
    assert set(engine.assets) == {A.key, B.key, C.key}
    assert {row["kind"] for row in engine.data.provenance["input_identities"]} == {"daily"}


def test_daily_fields_independent_window_and_hidden_future(tmp_path):
    store = warehouse(tmp_path)
    for asset in (A, B):
        store.write_daily_basic(pd.DataFrame({
            "trade_date": DATES, "pe_ttm": [5., 6., 7., 8., 999.], "pb": 2., "secret": 100.,
        }), code=asset.code)

    class Probe(DecisionStrategy):
        def requirements(self):
            return DataRequirements(
                universe="all_a", bars=BarRequest(("close",), 1),
                datasets=(FeatureRequest("daily_basic", ("pe_ttm",), lookback=2),),
            )

        def on_open(self, ctx):
            if ctx.trade_date == DATES[2]:
                rows = ctx.feature_history("daily_basic", A)
                assert rows.trade_date.tolist() == DATES[:2]
                assert list(rows) == ["trade_date", "pe_ttm"]
                rows.loc[1, "pe_ttm"] = -100
                assert ctx.feature("daily_basic", A)["pe_ttm"] == 6.
            with pytest.raises(ValueError, match="declared"):
                ctx.feature_history("financials", B)

        def on_close(self, ctx):
            rows = ctx.cross_section("daily_basic", [B.code, A.key, B.key])
            assert rows.asset.tolist() == [B.key, A.key]
            expected = 7. if ctx.trade_date == DATES[2] else 8.
            assert rows.pe_ttm.tolist() == [expected, expected]
            assert (rows.trade_date == ctx.trade_date).all()
            assert ctx.cross_section("daily_basic", []).empty

    engine = run(tmp_path, Probe())
    assert set(engine.data.datasets["daily_basic"].cache) == {A.key, B.key}
    assert not engine._price_cache


def test_report_period_publication_phase_revisions_and_suspension(tmp_path):
    store = warehouse(tmp_path)
    rows = pd.DataFrame([
        ("20230331", "20230415", "close", 1, 1.),
        ("20230630", "20230823", "open", 1, 2.),
        ("20230930", "20240105", "close", 1, 3.),
        ("20230930", "20240106", "close", 2, 4.),
        ("20230930", "20240108", "open", 3, 5.),
        ("20230930", "20240108", "close", 4, 6.),
        ("20231231", "20240425", "open", 1, 999.),
    ], columns=["report_period", "available_date", "available_phase", "revision", "roe"])
    for asset in (A, B, C):
        path = store.financials_path(asset.code)
        path.parent.mkdir(parents=True)
        selected = rows.iloc[:4] if asset == B else rows
        selected.iloc[::-1].to_parquet(path, index=False)

    class Probe(DecisionStrategy):
        def requirements(self):
            return DataRequirements(
                universe="all_a", bars=BarRequest(("close",), 1),
                datasets=(FinancialRequest(("roe",), periods=2),),
            )

        def on_open(self, ctx):
            if ctx.trade_date == DATES[2]:
                assert ctx.feature_history("financials", B).roe.tolist() == [1., 2.]
                self.first_open = ctx
            else:
                assert ctx.cross_section("financials").roe.tolist() == [5., 4., 5.]
                assert ctx.feature("financials", A)["revision"] == 3

        def on_close(self, ctx):
            assert self.first_open.feature("financials", B)["roe"] == 2.
            expected = [2., 3.] if ctx.trade_date == DATES[2] else [2., 6.]
            assert ctx.feature_history("financials", A).roe.tolist() == expected
            assert ctx.feature("financials", B)["roe"] == (3. if ctx.trade_date == DATES[2] else 4.)

    run(tmp_path, Probe())


def test_input_replaced_between_preparation_and_first_use_aborts(tmp_path):
    store = warehouse(tmp_path)

    class Probe(DecisionStrategy):
        def requirements(self):
            return DataRequirements(universe="all_a", bars=BarRequest(("close",), 1))

        def on_open(self, ctx):
            store.daily_bars_path(A.asset_type, A.code).write_bytes(b"changed")
            ctx.history(A)

    with pytest.raises(RuntimeError, match="input changed"):
        run(tmp_path, Probe())


def test_declaration_rejects_ambiguous_or_invalid_windows():
    with pytest.raises(ValueError, match="unique"):
        DataRequirements(features=("daily_basic",), datasets=(FeatureRequest("daily_basic", ("pb",)),))
    with pytest.raises(ValueError, match="positive"):
        FinancialRequest(("roe",), 0)
    with pytest.raises(ValueError, match="unknown"):
        BarRequest(("typo",), 20)


def test_expression_screener_uses_projected_daily_fields_and_respects_date(tmp_path):
    store = warehouse(tmp_path)
    for asset in (A, B, C):
        store.write_daily_basic(pd.DataFrame({
            "trade_date": DATES, "pe_ttm": [100., 100., 4., 50., 100.], "pb": 12.,
        }), code=asset.code)
    requirements = DataRequirements(
        universe="all_a", bars=BarRequest(("close",), 1),
        datasets=(FeatureRequest("daily_basic", ("pe_ttm",)),),
    )
    data = prepare_engine_data(requirements, scope(), Settings(paths=PathSettings(data_dir=tmp_path)))
    assert not data.datasets["daily_basic"].cache
    result = data.screener.screen(DATES[2], "pe_ttm < 5", universe="local", use_cache=False)
    assert set(result.codes) == {A.code, C.code}
    assert not data.screener.screen(DATES[3], "pe_ttm < 5", universe="local", use_cache=False).codes
    from app.indicators.expression import ExpressionError
    with pytest.raises(ExpressionError, match="pb"):
        data.screener.screen(DATES[2], "pb < 20", universe="local", use_cache=False)


@pytest.mark.parametrize("adjust", ["none", "hfq", "qfq"])
def test_lazy_bars_match_eager_prices_and_warmup_including_suspension(tmp_path, adjust):
    warehouse(tmp_path)
    market = scope().model_copy(update={"adjust": type(scope().adjust)(adjust)})
    settings = Settings(paths=PathSettings(data_dir=tmp_path))
    eager = prepare_engine_data(DataRequirements(universe="all_a", warmup_bars=1), market, settings)
    lazy = prepare_engine_data(
        DataRequirements(universe="all_a", bars=BarRequest(("close", "amount"), 1)), market, settings,
    )
    cols = ["trade_date", "open", "high", "low", "close", "volume", "amount"]
    for key, frame in lazy.bar_source.load(list(lazy.bars)):
        pd.testing.assert_frame_equal(frame[cols], eager.bars[key][cols])


def test_daily_session_index_is_incremental_and_uses_only_pinned_files(tmp_path, monkeypatch):
    from app.market.input_providers.calendar_index import refresh_calendar_index
    from app.market.input_providers.warehouse import WarehouseBars

    store = warehouse(tmp_path)
    settings = Settings(paths=PathSettings(data_dir=tmp_path))
    request = DataRequirements(universe="all_a", bars=BarRequest(("close",), lookback=1))
    raw = prepare_engine_data(request, scope(), settings)
    assert refresh_calendar_index(tmp_path) == {"indexed": 3, "scanned": 3}
    assert refresh_calendar_index(tmp_path)["scanned"] == 0
    reads = []
    old = WarehouseBars._dates

    def observe(self, key):
        reads.append(key)
        return old(self, key)

    monkeypatch.setattr(WarehouseBars, "_dates", observe)
    cached = prepare_engine_data(request, scope(), settings)
    assert not reads
    for key in raw.bars:
        pd.testing.assert_frame_equal(raw.bars[key], cached.bars[key])
    path = store.daily_bars_path(B.asset_type, B.code)
    replacement = pd.read_parquet(path).iloc[:-2]
    replacement.to_parquet(path, index=False)
    fresh = prepare_engine_data(request, scope(), settings)
    assert reads == [B.key]
    assert fresh.bars[B.key].trade_date.tolist() != cached.bars[B.key].trade_date.tolist()
    with pytest.raises(RuntimeError, match="input changed"):
        list(cached.bar_source.load([B.key]))
    assert refresh_calendar_index(tmp_path) == {"indexed": 3, "scanned": 1}
    reads.clear()
    prepare_engine_data(request, scope(), settings)
    assert not reads
    next((tmp_path / "indexes").glob("*.npz")).write_bytes(b"incomplete")
    prepare_engine_data(request, scope(), settings)
    assert set(reads) == {A.key, B.key, C.key}


def test_tiny_price_cache_evicts_related_state_and_can_reload(tmp_path, monkeypatch):
    warehouse(tmp_path)
    monkeypatch.setattr("app.backtest.engine.price_cache_budget", lambda: 1)

    class Probe(DecisionStrategy):
        def requirements(self):
            return DataRequirements(universe="all_a", bars=BarRequest(("close",), lookback=1))

        def on_close(self, ctx):
            first = ctx.history(A, 1)
            ctx.history(C, 1)
            pd.testing.assert_frame_equal(first, ctx.history(A, 1))

    engine = run(tmp_path, Probe())
    assert list(engine._price_cache) == [A.key]
    assert engine._price_bytes == engine._price_sizes[A.key]
    assert engine.price_loads >= 3
    assert C.key not in engine._close_indexes
