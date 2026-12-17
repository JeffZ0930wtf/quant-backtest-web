"""The pool clock, the trading account and the valuation clock are independent."""

from dataclasses import replace
from types import SimpleNamespace

import pandas as pd
import pytest

from app.backtest.context import StrategyContext
from app.backtest.costs import TradeCost
from app.backtest.data import DataRequirements, EngineData, PoolRequest
from app.backtest.engine import BacktestEngine
from app.backtest.orders import ExecutionPolicy
from app.backtest.strategy import DecisionStrategy
from app.data.reference_sync import CatalogWriter, _observations
from app.market.scope import AssetRef, MarketScope
from app.strategy_runtime import loader
from app.universe.catalog import catalog, describe, prepare_references
from app.universe.timeline import ReferenceData, UniverseClock, Valuation
from strategies.blocks.market.valuation import VALUATION, ValuationGate

A, B = "stock:600000.SH", "stock:000001.SZ"
CSI = "000300.SH"


@pytest.mark.parametrize("expr", ["a()", "()", "(all:stock", "stock:abc stock:xyz", "sw:A |", "sw:A / sw:B"])
def test_invalid_combinations(expr):
    with pytest.raises(ValueError):
        PoolRequest("x", expr)


def test_eligibility_changes_only_after_both_clocks_and_on_refresh():
    expr = "(members:large | members:small) & sw:tech - stock:blocked"
    data = ReferenceData(tuple(PoolRequest(f, expr, f) for f in ("daily", "weekly", "monthly")))
    data.interval("members:large", A, "20240101", "20240103", "20240104", "20240106")
    data.interval("members:small", B, "20240104", "20240101")
    data.interval("sw:tech", A, "20240101", "20240101")
    data.interval("sw:tech", B, "20240101", "20240101")
    data.interval("stock:blocked", B, "20240101", "20240101", "20240105")
    clock = UniverseClock(data)
    assert not clock.advance("20240102")
    change, = clock.advance("20240103")
    assert change.added == {A} and not change.removed
    assert not clock.advance("20240104")
    assert clock.advance("20240105")[0].members == {A, B}
    daily, weekly = clock.advance("20240108")
    assert daily.removed == {A} and weekly.added == {B}
    assert clock.members("monthly", "20240108") == frozenset()
    assert clock.advance("20240201")[0].members == {B}
    assert clock.members("daily", "20240103") == {A}
    assert clock.members("daily", "20240102") == frozenset()
    with pytest.raises(ValueError, match="未声明"):
        clock.members("other", "20240108")


def test_pool_events_precede_open_and_do_not_liquidate_or_cancel():
    pool = PoolRequest("test", "all:stock")
    data = ReferenceData((pool,))
    data.interval("all:stock", A, "20240102", "20240102", "20240103")
    events = []

    class Sample(DecisionStrategy):
        def requirements(self):
            return DataRequirements(assets=(A,), pools=(pool,))

        def on_universe_changed(self, ctx, change):
            assert ctx.phase == "open"
            assert ctx.universe_change("test") == change
            events.append((ctx.trade_date, change.added, change.removed))
            if change.removed:
                assert len(ctx.orders()) == 1 and ctx.position(A).quantity == 100
                assert ctx.universe("test", "20240102") == {A}

        def on_close(self, ctx):
            if ctx.trade_date == "20240102":
                ctx.buy(A, quantity=100, timing="same_close")
                ctx.buy(A, quantity=100, timing="next_open")
            else:
                assert not ctx.universe("test")
                assert ctx.position(A).quantity == 200
                assert ctx.price(A) == 11

    frame = pd.DataFrame([dict(trade_date=d, open=p, high=p, low=p, close=p, volume=10000)
                          for d, p in [("20240102", 10), ("20240103", 11)]])
    policy = ExecutionPolicy(cost=TradeCost(commission_bps=0, min_commission=0, stamp_duty_bps=0,
                                            slippage_bps=0, lot_size=100))
    BacktestEngine().run(Sample(), EngineData({A: frame}, {}, {}, {}, {}, references=data),
                         MarketScope(assets=[AssetRef.parse(A)]), execution_policy=policy)
    assert events == [("20240102", {A}, set()), ("20240103", set(), {A})]


def test_published_monthly_snapshots_expire_and_preserve_old_versions(tmp_path):
    req = DataRequirements(pools=(PoolRequest("p", "members:" + CSI),))
    versions = []
    for code in ("600000.SH", "000001.SZ"):
        writer = CatalogWriter(tmp_path)
        frame = pd.DataFrame([dict(trade_date="20240131", con_code=code, available_at="20240201")])
        writer.add("members:" + CSI, "沪深300", frame, "月度快照", "20240131")
        writer.publish()
        identities = []
        clock = UniverseClock(prepare_references(tmp_path, req, identities))
        assert not clock.advance("20240131")
        assert clock.advance("20240201")[0].members == {"stock:" + code}
        assert not clock.advance("20240316")
        assert clock.advance("20240317")[0].removed == {"stock:" + code}
        versions.append(tuple((i["asset"], i["sha256"]) for i in identities))
    assert versions[0] != versions[1]
    replay = UniverseClock(prepare_references(tmp_path, replace(req, reference_versions=versions[0]), []))
    assert replay.advance("20240201")[0].members == {A}
    assert "月度快照" in describe(tmp_path, req)[0]["message"]
    with pytest.raises(ValueError, match="最早"):
        describe(tmp_path, req, "20240131")


def test_valuation_no_same_day_leak_and_incremental_update(tmp_path):
    req = DataRequirements(valuation_indices=(CSI,))
    for day, pe in [("20240102", 12), ("20240103", 55)]:
        def query(api, **kw):
            assert api == "index_dailybasic"
            if pe == 55:
                assert kw["start_date"] == day
            return pd.DataFrame([dict(trade_date=day, pe=pe, pe_ttm=pe + 1, pb=1.5)])
        writer = CatalogWriter(tmp_path)
        _observations(writer, query, "valuation:" + CSI, 2024, day, catalog(tmp_path))
        writer.publish()
    refs = prepare_references(tmp_path, req, [])
    assert refs.valuation(CSI, "20240102") is None
    assert refs.valuation(CSI, "20240103") == Valuation("20240102", "20240103", 12, 13, 1.5)
    assert refs.valuation(CSI, "20240104").pe == 55
    engine = SimpleNamespace(strategy=DecisionStrategy(), data=SimpleNamespace(references=refs),
                             universes=UniverseClock(refs))
    ctx = StrategyContext(engine, "20240103", "20240102", "open")
    assert ctx.valuation(CSI).pe_ttm == 13
    with pytest.raises(ValueError, match="未来"):
        ctx.valuation(CSI, "20240104")
    with pytest.raises(ValueError, match="未来"):
        ctx.universe("any", "20240104")
    with pytest.raises(ValueError, match="未声明"):
        ctx.valuation("000905.SH")


def test_valuation_rules_are_optional_and_owned_by_strategy():
    for key in ("0AMV_multidx", "b1-gate-v5"):
        requirements = loader.load_strategy(key).requirements()
        assert requirements.pools == requirements.valuation_indices == ()
        timed = loader.load_strategy(key, {"valuation_mode": "pb", "valuation_index": "000905.SH"})
        assert timed.requirements().valuation_indices == ("000905.SH",)
    gate = ValuationGate(dict(VALUATION.defaults, valuation_mode="both", pe_max=20, pb_max=2))
    ctx = SimpleNamespace(trade_date="20240205")
    for pe, pb, expected in [(20, 2, True), (21, 1, False), (-3, 1, False), (15, None, False), (15, 2.1, False)]:
        ctx.valuation = lambda code: Valuation("20240202", "20240203", 99, pe, pb)
        assert gate.allows(ctx) == expected
    ctx.trade_date = "20240301"
    ctx.valuation = lambda code: Valuation("20240202", "20240203", 10, 10, 1)
    assert not gate.allows(ctx)
    assert ValuationGate(VALUATION.defaults).allows(None)


def test_only_declared_sources_loaded_and_empty_pool_never_widens(tmp_path):
    assert not prepare_references(tmp_path, DataRequirements(), []).events
    strategy = loader.load_strategy("b1-gate-v5", {"pool_mode": "intersection", "pool_frequency": "weekly"})
    req = strategy.requirements()
    assert req.pools[0].frequency == "weekly"
    assert strategy.select_candidates(SimpleNamespace(trade_date="20240102", universe=lambda name: frozenset())) == []
    with pytest.raises(ValueError, match="缺少历史数据"):
        prepare_references(tmp_path, req, [])
    with pytest.raises(ValueError, match="股票"):
        loader.load_strategy("b1-gate-v5", {"pool_mode": "expression", "pool_expression": "all:etf"})


def test_zero_weights_use_only_selected_etf_and_its_tracking_history():
    strategy = loader.load_strategy("0AMV_multidx", {
        "sleeves": "idx2000:0,idx500:1,idx300:0", "instrument_mode": "etf"})
    assert strategy.requirements().assets == ("etf:510500.SH",)
    assert strategy.requirements().pools[0].expression == "(etf:510500.SH & tracking:000905.SH)"


def test_replay_preserves_validated_versions_after_snapshot_redaction():
    from app.backtest.execution import _safe_replay_context, _safe_snapshot

    versions = {"valuation:000300.SH": "f" * 64, "sw:801080.SI": "a" * 64}
    lineage = dict(mode="derived", source_backtest_id="1" * 32, accepted_changes={"source": False, "data": True},
                   drift=[], reference_versions=versions)
    safe = _safe_snapshot({"lineage": _safe_replay_context(lineage)})
    assert safe["lineage"]["reference_versions"] == versions
    with pytest.raises(ValueError):
        _safe_replay_context(dict(lineage, reference_versions={"valuation:path/../": "a" * 64}))
