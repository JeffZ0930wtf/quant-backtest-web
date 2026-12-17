"""Four decision stages, strategy-specific behavior and reproducible source bundles."""

import hashlib
import shutil
from types import SimpleNamespace

import pandas as pd
import pytest

from app.strategy_runtime import loader
from app.strategy_runtime.template import generate_strategy_template
from strategies.blocks.direction import StockDirection
from strategies.blocks.market import MarketTiming

KEYS = ("b1-gate-v5", "0AMV_multidx")


@pytest.mark.parametrize("key", KEYS)
def test_catalog_and_save_as_include_all_four_stages(key):
    info = loader.source_info(key)
    stages = info["ui"]["stages"]
    assert [s["label"] for s in stages] == ["市场择时", "标的池", "标的筛选", "持仓管理"]
    fields = [p for s in stages for p in s["params"]]
    assert len(fields) == len(set(fields)) == len(info["default_params"])
    assert set(fields) == set(info["ui"]["parameters"])
    params = {"timing_model": "opening_bias", "bias_limit": 6.5, "amv_stop_mode": "confirm"}
    if key == KEYS[0]:
        params.update(ranking="score", direction_board="star", entry_ma=7)
    else:
        params.update(selection_ma=15, rebalance="daily")
    copy = loader.validate_source_request(loader.read_source(key), key="four-copy", label="四步副本", params=params)
    result = loader.load_source(copy["source"])
    assert result.label == "四步副本"
    assert all(result.params[name] == value for name, value in params.items())
    assert "from strategies.blocks.market.amv import" in copy["source"]


def test_frozen_source_runs_without_active_blocks_and_changes_with_dependency(tmp_path, monkeypatch):
    key = KEYS[1]
    source = loader.read_source(key)
    frozen = loader.freeze_source(source)
    assert hashlib.sha256(frozen.encode()).hexdigest() == loader.source_info(key)["source_hash"]
    assert loader.freeze_source(frozen) == frozen
    root = loader.PROJECT_ROOT
    monkeypatch.setattr(loader, "PROJECT_ROOT", tmp_path)
    assert loader.load_source(frozen).key == key
    blocks = tmp_path / "strategies" / "blocks"
    shutil.copytree(root / "strategies" / "blocks", blocks)
    (blocks / "selection" / "b1.py").write_text("raise RuntimeError('unused')")
    assert loader.freeze_source(source) == frozen
    with (blocks / "market" / "opening_bias.py").open("a") as f:
        f.write("# revision")
    assert loader.freeze_source(source) != frozen
    plain = generate_strategy_template("custom")
    assert loader.freeze_source(plain) == plain


def test_direction_applies_on_or_after_effective_day_only():
    direction = StockDirection({"direction_board": "shuangchuang",
                                "direction_schedule": "20240102=600000.SH,300750.SZ;20240201=688001.SH;20240220="})
    assert direction.on_date("20240101") == set()
    assert direction.allows("300750.SZ", direction.on_date("20240131"))
    assert not direction.allows("600000.SH", direction.on_date("20240131"))
    assert not direction.allows("300750.SZ", direction.on_date("20240201"))
    assert direction.allows("688001.SH", direction.on_date("20240201"))
    assert direction.on_date("20240221") == set()
    with pytest.raises(ValueError):
        loader.load_strategy(KEYS[0], {"direction_schedule": "20230229=000001.SZ"})


@pytest.mark.parametrize("key", KEYS)
def test_initial_bias_only_at_transition_and_isolated_per_run(key):
    p = dict(loader.load_strategy(key).params, timing_model="opening_bias")
    hot = pd.Series([100.0] * 8 + [103.0, 106.0])
    timing = MarketTiming(p)
    assert timing.update(hot, False).size == .5
    assert MarketTiming(p).update(hot, True).size == 1
    steady = timing.update(pd.concat([hot, pd.Series([105.])], ignore_index=True), True)
    assert steady.is_open and not steady.entry and steady.size == .5
    back = timing.update(pd.Series([100.] * 8 + [103., 106., 105., 111.]), True)
    assert back.size == 1 and back.restored
    assert not timing.update(pd.Series([100.] * 9 + [99.]), True).is_open


def test_b1_separate_screen_entry_hold_and_exit():
    strategy = loader.load_strategy(KEYS[0], {"entry_ma": 3, "timing_model": "always",
                                              "ranking": "score", "max_positions": 1})
    day = "20240104"
    prices = pd.DataFrame({"close": [10., 10., 9.9], "volume": [1., 1., 1.], "trade_date": ["20240102", "20240103", day]})
    key = "stock:000001.SZ"
    orders = []
    ctx = SimpleNamespace(trade_date=day, histories=lambda keys, bars: {key: prices.tail(bars)},
                          history=lambda *args, **kw: prices, feature=lambda *args: None,
                          selection=lambda name: [{"code": "000001.SZ", "score": 2.}],
                          positions=lambda book: [], series=lambda name: pd.Series([100., 101., 106.]),
                          sell=lambda *args, **kw: orders.append(kw), buy=lambda *args, **kw: orders.append(kw))
    assert len(strategy.select_candidates(ctx)) == 1
    strategy.on_bar(ctx)
    assert not orders  # selected, but below entry MA
    ctx.positions = lambda book: [SimpleNamespace(asset=key, quantity=300., entry_price=10., entry_date="20240102")]
    ctx.selection = lambda name: pytest.fail("Do not screen a full portfolio to decide whether to hold")
    strategy.on_bar(ctx)
    assert not orders
    strategy.orders.positions[key].stop_pending = True
    prices.loc[2, "close"] = 8.
    strategy._position_indicators.clear()
    strategy.on_bar(ctx)
    assert [o["reason"] for o in orders] == ["stop_loss"]


def test_index_filter_and_market_exit_are_independent():
    strategy = loader.load_strategy(KEYS[1], {"selection_ma": 3, "peak_stop": 0})
    asset = strategy.direction.assets[0]
    orders = []
    ctx = SimpleNamespace(trade_date="20240112", series=lambda name: pd.Series([100.] * 9 + [98.]),
                          positions=lambda book: [SimpleNamespace(asset=asset, book_id="idx2000")],
                          history=lambda *a, **kw: pytest.fail("exit needs no new candidate data"),
                          sell=lambda *a, **kw: orders.append(kw))
    strategy.on_close(ctx)
    assert [(o["reason"], o["timing"]) for o in orders] == [("ma_break", "next_open")]


def test_holding_period_can_run_without_technical_sell_rules():
    strategy = loader.load_strategy(KEYS[0], {"stock_exits": False, "hold_days": 2, "hold_days_enabled": True})
    dates = ["20240201", "20240202", "20240205"]
    ctx = SimpleNamespace(trade_date=dates[-1], series=lambda name: pd.Series([100.] * 3, index=dates))
    rules = SimpleNamespace(entry_date=dates[0], reached=False)
    assert not strategy.allow_hold(ctx, rules, 0.)
    assert strategy.allow_hold(ctx, rules, 10.)
    assert strategy.allow_hold(ctx, rules, -1.)


@pytest.mark.parametrize("mode", ["daily", "none"])
def test_index_hold_and_entry_rules_do_not_depend_on_selection(mode):
    strategy = loader.load_strategy(KEYS[1], {"timing_model": "always", "peak_stop": 0, "rebalance": mode})
    code = strategy._sleeves[0][0]
    asset = strategy.direction.assets[0]
    position = SimpleNamespace(asset=asset, book_id="main" if mode == "daily" else code)
    orders = []
    ctx = SimpleNamespace(trade_date="20240112", positions=lambda book: [position],
                          sell=lambda *a, **kw: orders.append(kw),
                          target_weights=lambda weights, **kw: orders.append(dict(kw, weights=weights)),
                          buy=lambda *a, **kw: pytest.fail("selection does not imply entry"))
    strategy.allow_entry = lambda ctx, asset, market: False
    strategy.allow_hold = lambda ctx, position: False
    strategy.on_close(ctx)
    assert [order["reason"] for order in orders] == ["hold_end"]
    if mode == "daily":
        assert not any(orders[0]["weights"].values())


def test_new_component_is_discovered_and_can_be_composed_without_registration(tmp_path, monkeypatch):
    monkeypatch.setattr(loader, "PROJECT_ROOT", tmp_path)
    root = tmp_path / "strategies" / "blocks"
    entry = root / "portfolio" / "entry"
    entry.mkdir(parents=True)
    (root / "selection").mkdir()
    (root / "selection" / "custom.py").write_text("THRESHOLD = 5\n")
    (entry / "new_rule.py").write_text(
        "from strategies.blocks.selection.custom import THRESHOLD\n"
        "def accept(value): return value > THRESHOLD\n"
    )
    source = (
        "from app.backtest.strategy import DecisionStrategy\n"
        "from strategies.blocks.selection.custom import THRESHOLD\n"
        "from strategies.blocks.portfolio.entry.new_rule import accept as buy\n"
        "class MyStrategy(DecisionStrategy):\n"
        "    key = 'demo'\n"
        "    def decision(self, value): return THRESHOLD, buy(value)\n"
    )
    assert loader.available_blocks() == ["portfolio.entry.new_rule", "selection.custom"]
    frozen = loader.freeze_source(source)
    assert frozen.count("THRESHOLD = 5") == 1
    assert loader.load_source(frozen).decision(6) == (5, True)
    (root / "selection" / "custom.py").write_text("THRESHOLD = 8\n")
    assert loader.load_source(source).decision(6) == (8, False)
    assert loader.load_source(frozen).decision(6) == (5, True)
    (entry / "new_rule.py").unlink()
    with pytest.raises(loader.StrategySourceError, match="portfolio.entry.new_rule"):
        loader.freeze_source(source)
    assert loader.load_source(frozen).decision(6) == (5, True)


def test_cycles_and_untracked_block_imports_fail_at_validation(tmp_path, monkeypatch):
    monkeypatch.setattr(loader, "PROJECT_ROOT", tmp_path)
    folder = tmp_path / "strategies" / "blocks" / "selection"
    folder.mkdir(parents=True)
    (folder / "left.py").write_text("from strategies.blocks.selection.right import x\n")
    (folder / "right.py").write_text("from strategies.blocks.selection.left import x\n")
    with pytest.raises(loader.StrategySourceError, match="selection.left -> selection.right -> selection.left"):
        loader.freeze_source("from strategies.blocks.selection.left import x")
    for statement in ("import strategies.blocks.selection.right", "from strategies.blocks.selection.right import *",
                      "def fn():\n    from strategies.blocks.selection.left import x"):
        with pytest.raises(loader.StrategySourceError):
            loader.freeze_source(statement)


def test_legacy_import_paths_and_frozen_exports_still_work():
    source = """from app.backtest.strategy import DecisionStrategy
from strategies.blocks.market import MarketTiming, TIMING_DEFAULTS
from strategies.blocks.direction import StockDirection, FixedDirection
from strategies.blocks.selection import b1_candidates, pick_candidates, above_average, select_indices
from strategies.blocks.portfolio import decision_stages, available_slots, allocated_weight
class LegacyCopy(DecisionStrategy):
    key = "old-copy"
    default_params = TIMING_DEFAULTS
    def slots(self):
        return available_slots(3, {"held"}, ["pending"])[1]
"""
    assert loader.load_source(source).slots() == 1
    assert loader.frozen_exports("old", "LIMIT = 7", ["LIMIT"]) == (7,)
