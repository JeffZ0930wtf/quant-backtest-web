"""Grid sweep for the 0AMV strategy (peak_stop × ma_window).

Every grid point calls the exact same engine as the strategy itself
(:func:`app.strategy.amv.run_amv_backtest`) — no duplicated logic.
"""

from __future__ import annotations

import itertools
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import pandas as pd

from app.strategy.amv import (
    DEFAULT_INITIAL_CASH,
    DEFAULT_PRICE_CODE,
    PROJECT_ROOT,
    load_amv_series,
    load_price_frame,
    run_amv_backtest,
    summarize_run,
)

DEFAULT_GRID: dict[str, list[Any]] = {
    "peak_stop": [0.03, 0.04, 0.05, 0.06],
    "ma_window": [8, 10, 13],
}

DEFAULT_SWEEP_PATH = PROJECT_ROOT / "results" / "sweep_amv.csv"

RESULT_COLUMNS = [
    "peak_stop",
    "ma_window",
    "total_return",
    "cagr",
    "max_drawdown",
    "trade_count",
    "win_rate",
    "sharpe",
    "calmar",
    "final_value",
]


def iter_grid(grid: Mapping[str, Sequence[Any]] | None = None) -> Iterable[dict[str, Any]]:
    axes = dict(grid or DEFAULT_GRID)
    keys = list(axes)
    for values in itertools.product(*(axes[key] for key in keys)):
        yield dict(zip(keys, values))


def run_sweep(
    px: pd.DataFrame | None = None,
    amv: pd.Series | None = None,
    *,
    grid: Mapping[str, Sequence[Any]] | None = None,
    price_code: str = DEFAULT_PRICE_CODE,
    cost_bps: float = 2.0,
    initial_cash: float = DEFAULT_INITIAL_CASH,
    entry_threshold: float = 4.0,
    entry_floor: float = 2.0,
    amv_stop: float = -2.3,
    amv_path: str | Path | None = None,
    calendar_path: str | Path | None = None,
) -> pd.DataFrame:
    """Run every grid combination and return one row per backtest."""
    if px is None:
        px = load_price_frame(price_code)
    if amv is None:
        amv = load_amv_series(amv_path, calendar_path)

    rows: list[dict[str, Any]] = []
    for combo in iter_grid(grid):
        nav, held, trades = run_amv_backtest(
            px,
            amv,
            entry_threshold=entry_threshold,
            entry_floor=entry_floor,
            peak_stop=float(combo["peak_stop"]),
            ma_window=int(combo["ma_window"]),
            amv_stop=amv_stop,
            cost_bps=cost_bps,
        )
        metrics = summarize_run(nav, held, trades, initial_cash=initial_cash)
        rows.append(
            {
                **combo,
                "total_return": metrics["total_return"],
                "cagr": metrics["cagr"],
                "max_drawdown": metrics["max_drawdown"],
                "trade_count": metrics["trade_count"],
                "win_rate": metrics["win_rate"],
                "sharpe": metrics["sharpe"],
                "calmar": metrics["calmar"],
                "final_value": metrics["final_value"],
            }
        )
    return pd.DataFrame(rows, columns=RESULT_COLUMNS)


def write_sweep_csv(
    frame: pd.DataFrame | None = None,
    path: str | Path | None = None,
    **sweep_kwargs: Any,
) -> Path:
    """Run (unless ``frame`` is given) the sweep and persist it as CSV."""
    target = Path(path) if path is not None else DEFAULT_SWEEP_PATH
    if frame is None:
        frame = run_sweep(**sweep_kwargs)
    target.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(target, index=False, encoding="utf-8")
    return target


def best_rows(frame: pd.DataFrame, count: int = 3, sort_by: str = "cagr") -> pd.DataFrame:
    return frame.sort_values(sort_by, ascending=False).head(count)


if __name__ == "__main__":
    result = run_sweep()
    target = write_sweep_csv(result)
    print(result.to_string(index=False))
    print(f"\nsweep rows: {len(result)} -> {target}")
    print("\nbest 3 by cagr:")
    print(best_rows(result, 3).to_string(index=False))
