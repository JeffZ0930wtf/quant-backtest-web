"""Tests for the walk-forward study and the daily signal chain."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.backtest.walkforward import build_folds, expand_grid, run_walkforward
from app.strategy.amv import load_amv_series, load_price_frame


@pytest.fixture(scope="module")
def amv() -> pd.Series:
    return load_amv_series()


@pytest.fixture(scope="module")
def px() -> pd.DataFrame:
    return load_price_frame()


def test_build_folds_tiles_without_overlap() -> None:
    folds = build_folds(1000, train_days=300, test_days=100)
    assert folds, "至少切出一折"
    for left, right in zip(folds, folds[1:]):
        assert left.test_end == right.test_start, "样本外窗口必须首尾相接"
    for fold in folds:
        assert fold.train_end - fold.train_start == 300
        assert fold.test_end - fold.test_start == 100
        assert fold.test_end <= 1000


def test_build_folds_rejects_short_samples() -> None:
    with pytest.raises(ValueError, match="无法切出"):
        build_folds(100, train_days=756, test_days=252)


def test_expand_grid_is_stable_and_complete() -> None:
    grid = {"peak_stop": [0.03, 0.04], "ma_window": [8, 10, 13]}
    combos = expand_grid(grid)
    assert len(combos) == 6
    assert combos[0] == {"peak_stop": 0.03, "ma_window": 8}
    assert combos[-1] == {"peak_stop": 0.04, "ma_window": 13}


def test_walkforward_runs_and_keeps_oos_isolated(amv: pd.Series, px: pd.DataFrame) -> None:
    result = run_walkforward(
        px,
        amv,
        grid={"peak_stop": [0.03, 0.04], "ma_window": [10, 13]},
        train_days=500,
        test_days=125,
        objective="calmar",
    )
    assert len(result.folds) >= 2
    assert result.config["grid_size"] == 4

    # every fold picks exactly one parameter set out of the grid
    for fold in result.folds:
        assert fold.chosen["peak_stop"] in {0.03, 0.04}
        assert fold.chosen["ma_window"] in {10, 13}
        assert fold.test_start <= fold.test_end

    # out-of-sample equity is the compounded fold returns, nothing more
    expected = 1.0
    for fold in result.folds:
        for rate in fold.test_returns:
            expected *= 1.0 + rate
    assert result.oos_values[-1] == pytest.approx(expected, rel=1e-9)
    assert result.oos_metrics["final_value"] > 0
    assert result.oos_metrics["max_drawdown"] <= 0

    # the fixed control is measured on exactly the same out-of-sample windows
    assert result.fixed_metrics["initial_value"] > 0
    payload = result.to_dict()
    assert payload["delta_cagr"] == pytest.approx(
        payload["oos"]["cagr"] - payload["fixed"]["cagr"]
    )
    assert json.loads(json.dumps(payload, ensure_ascii=False, default=str))


def test_walkforward_requires_enough_data(px: pd.DataFrame, amv: pd.Series) -> None:
    with pytest.raises(ValueError, match="无法切出"):
        run_walkforward(px.iloc[:200], amv, train_days=756, test_days=252)


# --------------------------------------------------------------------------- #
# daily signal chain
# --------------------------------------------------------------------------- #


def test_signal_on_a_known_entry_day(monkeypatch, tmp_path: Path) -> None:
    from app.signals import service as svc

    monkeypatch.setattr(
        svc,
        "signal_paths",
        lambda settings=None: svc.SignalPaths(
            signal_dir=tmp_path / "signals", ledger_path=tmp_path / "state" / "ledger.json"
        ),
    )
    record = svc.compute_signal("2026-11-27")
    assert record["as_of"] == "2026-11-27"
    assert record["action"] == "buy"
    assert record["position"]["in_position"] is True
    assert record["position"]["entry_date"] == "2026-11-27"
    assert record["signal"]["amv_pct"] > 4.0


def test_signal_keeps_position_after_end_of_sample(monkeypatch, tmp_path: Path) -> None:
    """The engine's bookkeeping ``eod`` liquidation must not look like a sell."""
    from app.signals import service as svc

    monkeypatch.setattr(
        svc,
        "signal_paths",
        lambda settings=None: svc.SignalPaths(
            signal_dir=tmp_path / "signals", ledger_path=tmp_path / "state" / "ledger.json"
        ),
    )
    record = svc.compute_signal("2026-11-30")
    assert record["position"]["in_position"] is True
    assert record["action"] == "hold"
    assert record["position"]["entry_date"] == "2026-11-27"


def test_signal_records_exit_reason(monkeypatch, tmp_path: Path) -> None:
    from app.signals import service as svc

    monkeypatch.setattr(
        svc,
        "signal_paths",
        lambda settings=None: svc.SignalPaths(
            signal_dir=tmp_path / "signals", ledger_path=tmp_path / "state" / "ledger.json"
        ),
    )
    record = svc.compute_signal("2018-10-08")
    assert record["action"] == "sell"
    assert record["reason"] == "intraday"
    assert "峰值回撤" in record["reason_text"]
    assert record["position"]["in_position"] is False


def test_signal_persist_is_idempotent(monkeypatch, tmp_path: Path) -> None:
    from app.signals import service as svc

    monkeypatch.setattr(
        svc,
        "signal_paths",
        lambda settings=None: svc.SignalPaths(
            signal_dir=tmp_path / "signals", ledger_path=tmp_path / "state" / "ledger.json"
        ),
    )
    svc.run_daily("2026-11-30")
    svc.run_daily("2026-11-30")
    index = json.loads((tmp_path / "signals" / "index.json").read_text(encoding="utf-8"))
    assert len(index) == 1
    assert index[0]["as_of"] == "2026-11-30"
    assert (tmp_path / "signals" / "2026-11-30.json").exists()


def test_ledger_roundtrip(monkeypatch, tmp_path: Path) -> None:
    from app.signals import service as svc

    monkeypatch.setattr(
        svc,
        "signal_paths",
        lambda settings=None: svc.SignalPaths(
            signal_dir=tmp_path / "signals", ledger_path=tmp_path / "state" / "ledger.json"
        ),
    )
    assert svc.read_ledger()["in_position"] is False
    svc.write_ledger({"in_position": True, "entry_date": "2026-11-27", "entry_price": 2.464})
    ledger = svc.read_ledger()
    assert ledger["in_position"] is True
    assert ledger["entry_price"] == pytest.approx(2.464)
    record = svc.compute_signal("2026-11-30")
    assert record["reconcile"]["match"] is True


def test_signal_api(monkeypatch, tmp_path: Path) -> None:
    from app.core.config import get_settings
    from app.main import create_app
    from app.signals import service as svc

    monkeypatch.setattr(
        svc,
        "signal_paths",
        lambda settings=None: svc.SignalPaths(
            signal_dir=tmp_path / "signals", ledger_path=tmp_path / "state" / "ledger.json"
        ),
    )
    get_settings.cache_clear()
    app = create_app(get_settings())
    with TestClient(app) as client:
        assert client.get("/signals/latest").status_code == 404
        response = client.post("/signals/run", json={"as_of": "2026-11-30"})
        assert response.status_code == 200
        body = response.json()
        assert body["as_of"] == "2026-11-30"
        assert body["position"]["in_position"] is True

        latest = client.get("/signals/latest").json()
        assert latest["as_of"] == "2026-11-30"

        history = client.get("/signals/history?limit=5").json()
        assert history["count"] == 1

        ledger = client.put(
            "/signals/ledger",
            json={"in_position": True, "entry_date": "2026-11-27", "entry_price": 2.464},
        ).json()
        assert ledger["ledger"]["in_position"] is True

        detail = client.get("/signals/ledger").json()
        assert detail["model"]["in_position"] is True
