"""Walk-forward validation for the 0AMV strategy family.

The point of this module is to answer a single question that a plain backtest
cannot: *does picking parameters on past data actually transfer to the next
period?*  It splits the sample into consecutive folds, selects parameters on
each fold's in-sample window, then evaluates **only** on the untouched
out-of-sample window.  The out-of-sample windows do not overlap, so their
daily returns can be chained into one honest equity curve.

Design notes
------------
* Folds are built on *trading-day counts*, not calendar dates, so every fold has
  the same statistical weight even across holidays.
* Selection is by ``calmar`` by default (CAGR / |max drawdown|).  CAGR alone
  rewards the single luckiest parameter; Calmar at least asks the parameter to
  earn its return without taking on proportional drawdown.
* Each fold starts flat.  A position that would have been open at the fold
  boundary is not carried in, because the fold's in-sample window would then
  leak the entry decision into the test window.
* ``run_amv_backtest`` computes ``pct`` / ``two`` / rolling MA from the *whole*
  AMV series, so slicing ``px`` never loses moving-average warm-up.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

from app.backtest.metrics import MetricsInput, compute_metrics
from app.strategy.amv import run_amv_backtest

#: Default in-sample parameter grid (4 x 3 = 12 combinations).
DEFAULT_GRID: dict[str, list[float]] = {
    "peak_stop": [0.03, 0.04, 0.05, 0.06],
    "ma_window": [8, 10, 13],
}

#: 3 years in-sample, 1 year out-of-sample (in trading days).
DEFAULT_TRAIN_DAYS = 756
DEFAULT_TEST_DAYS = 252


@dataclass(frozen=True)
class Fold:
    """One in-sample / out-of-sample split, expressed as positional ranges."""

    index: int
    train_start: int
    train_end: int  # exclusive
    test_start: int
    test_end: int  # exclusive


@dataclass
class FoldResult:
    """Chosen parameters and the realised metrics for one fold."""

    fold: int
    train_start: str
    train_end: str
    test_start: str
    test_end: str
    chosen: dict[str, float]
    train_score: float
    train_metrics: dict[str, Any]
    test_metrics: dict[str, Any]
    test_trades: int
    test_returns: list[float] = field(default_factory=list)
    test_round_trips: list[float] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "fold": self.fold,
            "train_start": self.train_start,
            "train_end": self.train_end,
            "test_start": self.test_start,
            "test_end": self.test_end,
            "chosen": dict(self.chosen),
            "train_score": self.train_score,
            "train_cagr": self.train_metrics.get("cagr"),
            "test_cagr": self.test_metrics.get("cagr"),
            "test_max_drawdown": self.test_metrics.get("max_drawdown"),
            "test_sharpe": self.test_metrics.get("sharpe"),
            "test_trades": self.test_trades,
        }


@dataclass
class WalkForwardResult:
    """Aggregate result of a walk-forward run."""

    folds: list[FoldResult]
    oos_values: list[float]
    oos_metrics: dict[str, Any]
    fixed_metrics: dict[str, Any]
    selection: dict[str, dict[str, int]]
    config: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "config": dict(self.config),
            "folds": [item.to_dict() for item in self.folds],
            "oos": dict(self.oos_metrics),
            "fixed": dict(self.fixed_metrics),
            "selection": {key: dict(value) for key, value in self.selection.items()},
            "delta_cagr": float(self.oos_metrics.get("cagr", 0.0))
            - float(self.fixed_metrics.get("cagr", 0.0)),
        }


def build_folds(
    size: int,
    *,
    train_days: int = DEFAULT_TRAIN_DAYS,
    test_days: int = DEFAULT_TEST_DAYS,
    step_days: int | None = None,
) -> list[Fold]:
    """Build non-overlapping out-of-sample folds over ``size`` bars.

    ``step_days`` defaults to ``test_days``: the test windows tile the sample
    without overlap, which is what makes chaining the returns legitimate.
    """
    train_days = int(train_days)
    test_days = int(test_days)
    step_days = int(step_days or test_days)
    if train_days <= 0 or test_days <= 0 or step_days <= 0:
        msg = "train_days / test_days / step_days 必须为正整数。"
        raise ValueError(msg)
    if size < train_days + test_days:
        msg = (
            f"样本只有 {size} 根 bar，少于 train_days+test_days={train_days + test_days}，"
            "无法切出一折。"
        )
        raise ValueError(msg)

    folds: list[Fold] = []
    start = 0
    order = 0
    while start + train_days + test_days <= size:
        train_start = start
        train_end = start + train_days
        test_start = train_end
        test_end = test_start + test_days
        folds.append(
            Fold(
                index=order,
                train_start=train_start,
                train_end=train_end,
                test_start=test_start,
                test_end=test_end,
            )
        )
        order += 1
        start += step_days
    return folds


def expand_grid(grid: Mapping[str, Sequence[Any]]) -> list[dict[str, Any]]:
    """Cartesian product of a parameter grid, in stable order."""
    keys = list(grid.keys())
    if not keys:
        return [{}]
    combinations: list[dict[str, Any]] = [{}]
    for key in keys:
        values = list(grid[key])
        if not values:
            msg = f"参数 {key} 的候选值为空。"
            raise ValueError(msg)
        combinations = [{**base, key: value} for base in combinations for value in values]
    return combinations


def _window_metrics(nav: pd.Series, held: pd.Series, trades: pd.DataFrame) -> dict[str, Any]:
    """CONTRACT §4 metrics for a unit-NAV run (reuses the shared metric block)."""
    values = [1_000_000.0 * float(v) for v in nav.to_numpy(dtype=float)]
    if not values:
        return compute_metrics(MetricsInput(values=[1_000_000.0, 1_000_000.0]))
    if len(values) == 1:
        values = [values[0], values[0]]
    round_trips = [float(v) for v in trades["ret"].to_numpy(dtype=float)] if len(trades) else []
    exposure = float(held.mean()) if len(held) else 0.0
    mean_equity = float(np.mean(values))
    years = max((len(values) - 1) / 252.0, 1e-9)
    traded = 0.0
    if len(trades) and mean_equity > 0:
        for row in trades.itertuples():
            base = float(row.cash0) * 1_000_000.0
            traded += base + base * (1.0 + float(row.ret))
    turnover = traded / mean_equity / years if mean_equity > 0 else 0.0
    return compute_metrics(
        MetricsInput(
            values=values,
            round_trip_returns=round_trips,
            exposure=exposure,
            turnover=turnover,
        )
    )


def _run_window(
    px: pd.DataFrame,
    amv: pd.Series,
    params: Mapping[str, Any],
    start: int,
    end: int,
) -> tuple[pd.Series, pd.Series, pd.DataFrame]:
    """Run the engine on ``px.iloc[start:end]`` with the full AMV series."""
    window = px.iloc[start:end]
    if window.empty:
        msg = "回测窗口为空。"
        raise ValueError(msg)
    nav, held, trades = run_amv_backtest(
        window,
        amv,
        peak_stop=float(params.get("peak_stop", 0.04)),
        ma_window=int(params.get("ma_window", 10)),
        entry_threshold=float(params.get("entry_threshold", 4.0)),
        entry_floor=float(params.get("entry_floor", 2.0)),
        amv_stop=float(params.get("amv_stop", -2.3)),
        cost_bps=float(params.get("cost_bps", 2.0)),
    )
    return nav, held, trades


def _score(metrics: Mapping[str, Any], objective: str) -> float:
    value = metrics.get(objective, 0.0)
    try:
        score = float(value)
    except (TypeError, ValueError):
        return float("-inf")
    if not np.isfinite(score):
        return float("-inf")
    return score


def run_walkforward(
    px: pd.DataFrame,
    amv: pd.Series,
    *,
    grid: Mapping[str, Sequence[Any]] | None = None,
    objective: str = "calmar",
    train_days: int = DEFAULT_TRAIN_DAYS,
    test_days: int = DEFAULT_TEST_DAYS,
    step_days: int | None = None,
    fixed_params: Mapping[str, Any] | None = None,
) -> WalkForwardResult:
    """Run a full walk-forward study.

    Returns per-fold selections plus two comparable out-of-sample curves:
    ``oos_metrics`` (parameters re-selected every fold) and ``fixed_metrics``
    (the fixed configuration held throughout).  The second one is the control:
    if re-selection cannot beat "always use 4% / MA10", the grid is not adding
    information and should not be shipped as a tuning feature.
    """
    frame = px.sort_index()
    if frame.empty:
        msg = "价格序列为空，无法做 walk-forward。"
        raise ValueError(msg)
    index = frame.index
    folds = build_folds(len(frame), train_days=train_days, test_days=test_days, step_days=step_days)
    combos = expand_grid(grid or DEFAULT_GRID)
    control = dict(fixed_params or {"peak_stop": 0.04, "ma_window": 10})

    fold_results: list[FoldResult] = []
    oos_returns: list[float] = []
    fixed_returns: list[float] = []
    selection: dict[str, dict[str, int]] = {key: {} for key in (grid or DEFAULT_GRID)}

    for fold in folds:
        best: tuple[float, dict[str, Any], dict[str, Any]] | None = None
        for params in combos:
            nav, held, trades = _run_window(frame, amv, params, fold.train_start, fold.train_end)
            metrics = _window_metrics(nav, held, trades)
            score = _score(metrics, objective)
            if best is None or score > best[0]:
                best = (score, dict(params), metrics)
        assert best is not None  # combos is never empty
        best_score, chosen, train_metrics = best

        nav, held, trades = _run_window(frame, amv, chosen, fold.test_start, fold.test_end)
        test_metrics = _window_metrics(nav, held, trades)
        test_returns = nav.pct_change().fillna(0.0).to_numpy(dtype=float).tolist()
        test_round_trips = (
            [float(v) for v in trades["ret"].to_numpy(dtype=float)] if len(trades) else []
        )

        nav_fixed, held_fixed, trades_fixed = _run_window(
            frame, amv, control, fold.test_start, fold.test_end
        )
        fixed_returns.extend(nav_fixed.pct_change().fillna(0.0).to_numpy(dtype=float).tolist())
        oos_returns.extend(test_returns)

        for key in selection:
            label = str(chosen.get(key))
            selection[key][label] = selection[key].get(label, 0) + 1

        fold_results.append(
            FoldResult(
                fold=fold.index,
                train_start=str(index[fold.train_start].date()),
                train_end=str(index[fold.train_end - 1].date()),
                test_start=str(index[fold.test_start].date()),
                test_end=str(index[fold.test_end - 1].date()),
                chosen=chosen,
                train_score=float(best_score),
                train_metrics=train_metrics,
                test_metrics=test_metrics,
                test_trades=int(len(trades)),
                test_returns=test_returns,
                test_round_trips=test_round_trips,
            )
        )

    oos_values = _compound(oos_returns)
    fixed_values = _compound(fixed_returns)
    # Out-of-sample metrics: trade stats come from the concatenated fold trades,
    # exposure is approximated by the share of folds spent invested.
    oos_round_trips = [item for fold in fold_results for item in fold.test_round_trips]
    oos_exposure = float(
        np.mean([item.test_metrics.get("exposure", 0.0) for item in fold_results]) if fold_results else 0.0
    )
    oos_turnover = float(
        np.mean([item.test_metrics.get("turnover", 0.0) for item in fold_results])
        if fold_results
        else 0.0
    )
    oos_metrics = compute_metrics(
        MetricsInput(
            values=oos_values,
            round_trip_returns=oos_round_trips,
            exposure=oos_exposure,
            turnover=oos_turnover,
        )
    )
    fixed_metrics = compute_metrics(
        MetricsInput(
            values=fixed_values,
            round_trip_returns=oos_round_trips,
            exposure=oos_exposure,
            turnover=oos_turnover,
        )
    )
    config = {
        "objective": objective,
        "train_days": int(train_days),
        "test_days": int(test_days),
        "step_days": int(step_days or test_days),
        "folds": len(folds),
        "grid_size": len(combos),
        "grid": {key: list(values) for key, values in (grid or DEFAULT_GRID).items()},
        "fixed_params": control,
        "start_date": str(index[0].date()),
        "end_date": str(index[-1].date()),
    }
    return WalkForwardResult(
        folds=fold_results,
        oos_values=oos_values,
        oos_metrics=oos_metrics,
        fixed_metrics=fixed_metrics,
        selection=selection,
        config=config,
    )


def _compound(returns: Iterable[float]) -> list[float]:
    """Turn a daily-return stream into an equity path starting at 1.0."""
    value = 1.0
    path = [value]
    for item in returns:
        rate = float(item)
        if not np.isfinite(rate):
            rate = 0.0
        value *= 1.0 + rate
        path.append(value)
    return path


def folds_frame(result: WalkForwardResult) -> pd.DataFrame:
    """Per-fold table, handy for a CSV export or a quick eyeball."""
    return pd.DataFrame([item.to_dict() for item in result.folds])
