"""0AMV v5 fixed-sleeve multi-index portfolio.

The 0AMV gate is market-wide: every sleeve switches on/off on the same signal,
so "run v5 on three indices separately" and "run v5 on the basket" differ only
in whether the weights are pulled back to target.

* ``sleeves`` — ``code:weight`` pairs, weights are relative (normalized);
* ``rebalance="none"`` — buy the split once, let the weights drift;
* ``rebalance="daily"`` — pull back to target every close (no extra cost);
* ``two_day_exit`` / ``two_day_floor`` — the v5 dive exit (0 disables it).

The sleeves are read from the reference CSV set (``amv_bt/data``), not from the
web "标的" box — the same convention as ``amv-0amv``.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Any

import numpy as np
import pandas as pd

from app.backtest.metrics import MetricsInput, compute_metrics, drawdown_series
from app.market.scope import AssetRef, AssetType
from app.strategy.amv import (
    DEFAULT_AMV_PATH,
    DEFAULT_CALENDAR_PATH,
    DEFAULT_INITIAL_CASH,
    _date_text,
    entry_reason,
    exit_reason,
    load_amv_series,
    load_price_frame,
    resolve_amv_path,
    run_amv_backtest,
)
from app.strategy.base import (
    BaseStrategy,
    EquityPoint,
    PerformanceMetrics,
    StrategyContext,
    StrategyResult,
    TradeRecord,
)

DEFAULT_SLEEVES = "idx2000:0.7,idx500:0.2,idx300:0.1"

#: Default parameters exposed to the HTTP layer (must stay JSON serializable).
AMV_PORTFOLIO_DEFAULTS: dict[str, Any] = {
    "sleeves": DEFAULT_SLEEVES,
    "entry_threshold": 4.0,
    "entry_floor": 2.0,
    "peak_stop": 0.04,
    "ma_window": 10,
    "amv_stop": -2.3,
    "two_day_exit": 3.4,
    "two_day_floor": 1.5,
    "rebalance": "none",
    "cost_bps": 2.0,
    "initial_cash": DEFAULT_INITIAL_CASH,
    "amv_path": DEFAULT_AMV_PATH,
    "calendar_path": DEFAULT_CALENDAR_PATH,
}

#: reference CSV code -> (asset type, display code)
_DISPLAY_ASSETS: dict[str, tuple[AssetType, str]] = {
    "idx2000": (AssetType.INDEX, "932000.CSI"),
    "idx500": (AssetType.INDEX, "000905.SH"),
    "idx300": (AssetType.INDEX, "000300.SH"),
    "etf512100_qfq": (AssetType.ETF, "512100.SH"),
    "etf510300": (AssetType.ETF, "510300.SH"),
    "etf510500": (AssetType.ETF, "510500.SH"),
}

_REBALANCE_MODES = {"none", "daily"}


def parse_sleeves(text: str) -> list[tuple[str, float]]:
    """Parse ``idx2000:0.7,idx500:0.2,idx300:0.1`` into normalized pairs.

    Weights are relative: ``idx2000:70,idx500:20,idx300:10`` and
    ``idx2000:0.7,idx500:0.2,idx300:0.1`` are equivalent.
    """
    raw = str(text or "").replace("，", ",").replace("；", ",").replace(";", ",")
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    if not parts:
        msg = "sleeves 不能为空，格式如 idx2000:0.7,idx500:0.2,idx300:0.1"
        raise ValueError(msg)
    parsed: list[tuple[str, float]] = []
    for part in parts:
        code, sep, weight = part.partition(":")
        code = code.strip()
        if not sep or not code:
            msg = f"sleeves 片段格式不对：{part!r}（应为 代码:权重）"
            raise ValueError(msg)
        try:
            value = float(weight)
        except ValueError as exc:
            msg = f"sleeves 权重不是数字：{part!r}"
            raise ValueError(msg) from exc
        if not np.isfinite(value) or value <= 0:
            msg = f"sleeves 权重必须为正数：{part!r}"
            raise ValueError(msg)
        parsed.append((code, value))
    total = float(sum(value for _, value in parsed))
    if total <= 0:
        msg = "sleeves 权重之和必须大于 0"
        raise ValueError(msg)
    return [(code, value / total) for code, value in parsed]


def _display_asset(code: str) -> AssetRef:
    asset_type, display = _DISPLAY_ASSETS.get(code.strip().lower(), (AssetType.INDEX, code))
    return AssetRef(asset_type=asset_type, code=display)


def _sleeve_stats(nav: pd.Series) -> dict[str, float]:
    total = float(nav.iloc[-1] - 1.0)
    years = max((len(nav) - 1) / 252.0, 1e-9)
    cagr = float(nav.iloc[-1] ** (1.0 / years) - 1.0) if nav.iloc[-1] > 0 else -1.0
    drawdown = float((nav / nav.cummax() - 1.0).min())
    return {"total_return": total, "cagr": cagr, "max_drawdown": drawdown}


@dataclass(frozen=True)
class AmvV5PortfolioStrategy(BaseStrategy):
    """0AMV v5 gate applied to a fixed multi-index sleeve portfolio."""

    name: str = "amv-v5-portfolio"
    sleeves: str = DEFAULT_SLEEVES
    entry_threshold: float = 4.0
    entry_floor: float = 2.0
    peak_stop: float = 0.04
    ma_window: int = 10
    amv_stop: float = -2.3
    two_day_exit: float = 3.4
    two_day_floor: float = 1.5
    rebalance: str = "none"
    cost_bps: float = 2.0
    initial_cash: float = DEFAULT_INITIAL_CASH
    amv_path: str = DEFAULT_AMV_PATH
    calendar_path: str = DEFAULT_CALENDAR_PATH

    @classmethod
    def parameter_defaults(cls) -> dict[str, Any]:
        return dict(AMV_PORTFOLIO_DEFAULTS)

    def parameters(self) -> dict[str, Any]:
        return {field.name: getattr(self, field.name) for field in fields(self)}

    def __repr__(self) -> str:
        return (
            f"AmvV5PortfolioStrategy(sleeves={self.sleeves!r}, rebalance={self.rebalance!r}, "
            f"two_day_exit={self.two_day_exit}, two_day_floor={self.two_day_floor})"
        )

    def run(self, context: StrategyContext) -> StrategyResult:
        mode = str(self.rebalance).strip().lower()
        if mode not in _REBALANCE_MODES:
            msg = f"rebalance 只支持 none / daily，收到：{self.rebalance}"
            raise ValueError(msg)
        sleeves = parse_sleeves(self.sleeves)
        amv = load_amv_series(self.amv_path, self.calendar_path)
        start = getattr(context.scope, "start_date", None)
        end = getattr(context.scope, "end_date", None)
        start_ts = pd.to_datetime(str(start), format="%Y%m%d") if start else None
        end_ts = pd.to_datetime(str(end), format="%Y%m%d") if end else None

        runs: dict[str, dict[str, Any]] = {}
        for code, _weight in sleeves:
            try:
                px = load_price_frame(code)
            except (FileNotFoundError, OSError) as exc:
                msg = f"价格序列 {code} 不可用：{exc}"
                raise ValueError(msg) from exc
            if start_ts is not None:
                px = px.loc[start_ts:]
            if end_ts is not None:
                px = px.loc[:end_ts]
            if px.empty:
                msg = f"价格序列 {code} 在所选区间内没有数据。"
                raise ValueError(msg)
            nav, held, trades = run_amv_backtest(
                px,
                amv,
                entry_threshold=self.entry_threshold,
                entry_floor=self.entry_floor,
                peak_stop=self.peak_stop,
                ma_window=self.ma_window,
                amv_stop=self.amv_stop,
                two_day_exit=self.two_day_exit,
                two_day_floor=self.two_day_floor,
                cost_bps=self.cost_bps,
            )
            runs[code] = {"nav": nav, "held": held, "trades": trades}

        navs = pd.concat({code: runs[code]["nav"] for code, _ in sleeves}, axis=1).sort_index()
        navs = navs.ffill()
        common_start = max(runs[code]["nav"].index[0] for code, _ in sleeves)
        common_end = min(runs[code]["nav"].index[-1] for code, _ in sleeves)
        if common_start >= common_end:
            msg = "各腿的价格区间没有重叠，无法拼成组合。"
            raise ValueError(msg)
        frame = navs.loc[common_start:common_end].dropna()
        if len(frame) < 2:
            msg = "组合区间太短（少于 2 个交易日）。"
            raise ValueError(msg)
        # rebase each sleeve to 1.0 at the common start so the split is exact
        frame = frame / frame.iloc[0]

        if mode == "daily":
            returns = frame.pct_change().fillna(0.0)
            blend = sum(weight * returns[code] for code, weight in sleeves)
            nav = (1.0 + blend).cumprod()
        else:
            nav = sum(weight * frame[code] for code, weight in sleeves)

        initial_cash = float(self.initial_cash)
        values = [float(value) * initial_cash for value in nav]
        drawdowns = drawdown_series(values)
        equity_curve = [
            EquityPoint(
                trade_date=_date_text(trade_date),
                value=value,
                return_rate=value / initial_cash - 1.0,
                drawdown=drawdown,
            )
            for trade_date, value, drawdown in zip(nav.index, values, drawdowns)
        ]

        cost = float(self.cost_bps) / 1e4
        records: list[TradeRecord] = []
        trade_returns: list[float] = []
        traded_amount = 0.0
        two_day_exits = 0
        for code, weight in sleeves:
            asset = _display_asset(code)
            cash_scale = float(weight) * initial_cash
            for row in runs[code]["trades"].itertuples():
                cash0 = float(row.cash0) * cash_scale
                entry_px = float(row.entry_px)
                exit_px = float(row.exit_px)
                quantity = cash0 / entry_px
                buy_fee = cash0 * cost / (1.0 + cost)
                sell_amount = quantity * exit_px
                sell_fee = sell_amount * cost / (1.0 - cost) if cost < 1.0 else 0.0
                if str(row.exit_why) == "amv2d":
                    two_day_exits += 1
                trade_returns.append(float(row.ret) * float(weight))
                traded_amount += cash0 * (2.0 + float(row.ret))
                records.append(
                    TradeRecord(
                        trade_date=_date_text(row.entry_date),
                        asset=asset,
                        side="buy",
                        price=entry_px,
                        quantity=quantity,
                        amount=cash0,
                        fee=buy_fee,
                        reason=entry_reason(str(row.entry_why)),
                        cash_after=0.0,
                        position_after=quantity,
                    )
                )
                records.append(
                    TradeRecord(
                        trade_date=_date_text(row.exit_date),
                        asset=asset,
                        side="sell",
                        price=exit_px,
                        quantity=quantity,
                        amount=sell_amount,
                        fee=sell_fee,
                        reason=exit_reason(str(row.exit_why)),
                        cash_after=sell_amount,
                        position_after=0.0,
                        pnl=sell_amount - cash0,
                    )
                )
        records.sort(key=lambda item: (item.trade_date, item.asset.code, item.side))

        mean_equity = float(np.mean(values)) if values else 0.0
        years = max((len(values) - 1) / 252.0, 1e-9)
        turnover = traded_amount / mean_equity / years if mean_equity > 0 else 0.0
        exposure = float(sum(float(weight) * float(runs[code]["held"].mean()) for code, weight in sleeves))
        metrics = PerformanceMetrics(
            **compute_metrics(
                MetricsInput(
                    values=values,
                    round_trip_returns=trade_returns,
                    exposure=exposure,
                    turnover=turnover,
                )
            )
        )

        sleeve_payload = []
        for code, weight in sleeves:
            sleeve_nav = runs[code]["nav"]
            stats = _sleeve_stats(sleeve_nav)
            sleeve_payload.append(
                {
                    "code": code,
                    "asset": _display_asset(code).key,
                    "weight": round(float(weight), 6),
                    "first_date": _date_text(sleeve_nav.index[0]),
                    "last_date": _date_text(sleeve_nav.index[-1]),
                    "trade_count": int(len(runs[code]["trades"])),
                    **{key: round(float(value), 6) for key, value in stats.items()},
                }
            )

        scope = context.scope.model_copy(update={"assets": [_display_asset(code) for code, _ in sleeves]})
        payload = {
            "parameters": self.parameters(),
            "sleeves": sleeve_payload,
            "rebalance": mode,
            "effective_start": _date_text(frame.index[0]),
            "effective_end": _date_text(frame.index[-1]),
            "amv_source": str(resolve_amv_path(self.amv_path)),
            "trade_count": int(len(records) // 2),
            "two_day_exit_count": int(two_day_exits),
            "note": (
                "权重为相对比例（自动归一化）；sleeve 价格来自 amv_bt/data 参考 CSV；"
                "rebalance=daily 不计调仓成本，trade 金额按目标权重折算。"
            ),
        }
        return StrategyResult(
            strategy_name=self.name,
            scope=scope,
            payload=payload,
            equity_curve=equity_curve,
            trades=records,
            metrics=metrics,
        )
