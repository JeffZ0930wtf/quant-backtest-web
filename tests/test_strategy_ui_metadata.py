from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pandas as pd

from app.strategy_runtime import loader
from app.strategy_runtime.template import generate_strategy_template


ROOT = Path(__file__).resolve().parents[1]


def test_active_strategy_catalog_exposes_complete_ui_metadata() -> None:
    b1 = loader.source_info("b1-gate-v5")
    amv = loader.source_info("0AMV_multidx")

    assert b1["description"]
    assert set(b1["default_params"]) == set(b1["ui"]["parameters"])
    assert b1["default_params"]["hold_days"] == 999
    assert b1["default_params"]["hold_days_enabled"] is True
    assert b1["ui"]["parameters"]["min_gain"]["label"] == "期限内最低涨幅"
    assert b1["ui"]["parameters"]["mv_max"]["blank_value"] == 1_000_000_000.0
    assert b1["ui"]["parameters"]["amv_exit_mode"]["options"] == [
        {"value": "full", "label": "全部退出"},
        {"value": "trim", "label": "按均线减仓"},
    ]

    assert amv["description"]
    assert set(amv["default_params"]) == set(amv["ui"]["parameters"])
    weights = amv["ui"]["parameters"]["sleeves"]
    assert weights["type"] == "weights"
    assert weights["scale"] == 100
    assert [option["value"] for option in weights["options"]] == ["idx2000", "idx500", "idx300"]


def test_generated_strategy_template_explains_parameter_ui_metadata() -> None:
    source = generate_strategy_template("metadata-template")
    strategy = loader.load_source(source, key="metadata-template")

    assert "ui = {\"parameters\": {}}" in source
    assert '"label": "回看天数"' in source
    assert '"options": [' in source
    assert strategy.ui == {"parameters": {}}


def _b1_test_support():
    path = ROOT / "tests" / "test_migrated_b1_gate.py"
    spec = importlib.util.spec_from_file_location("qbw_b1_hold_days_test_support", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_b1_hold_days_can_be_disabled_without_reinterpreting_999() -> None:
    support = _b1_test_support()
    strategy_class = support._strategy_class()
    strategy = strategy_class({
        "max_positions": 1,
        "hold_days_enabled": False,
        "hold_days": 2,
        "min_gain": 3.0,
        "shadow_exit": False,
        "white_trim": False,
        "stop_loss": 0.0,
    })
    asset = support._asset("000088.SZ")
    dates = pd.bdate_range("2024-01-02", periods=7).strftime("%Y%m%d").tolist()
    selections = {
        "b1": pd.DataFrame({"trade_date": [dates[1]], "code": [asset.code], "score": [2.0]})
    }
    result = support._run(
        strategy,
        [asset],
        dates,
        {asset.key: support._flat_bars(dates)},
        [100.0, 105.0, *([105.0] * (len(dates) - 2))],
        selections=selections,
    )

    assert len([trade for trade in result.trades if trade.side == "buy"]) == 1
    assert not [trade for trade in result.trades if trade.side == "sell"]
    defaults = strategy_class().default_params
    assert defaults["hold_days"] == 999
    assert defaults["hold_days_enabled"] is True
