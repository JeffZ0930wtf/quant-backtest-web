"""统一回测引擎：**一个入口，标的数量由策略决定**。

引擎只做四件事：撮合、成本、记账、绩效。择时/选标的/仓位全部来自策略
（``app.strategy.api.Strategy``）。``universe`` 里 1 个标的就是原来的
「单标的回测」，N 个标的就是原来的「组合回测」——代码路径只有这一条。

执行语义
--------
每个交易日 t 依次做四步：

1. **开盘**：执行 t-1 收盘挂出的 ``next_open`` 委托（停牌/一字板顺延）；
2. **盘中**：检查 ``ctx.stop()`` 设的止损价，最低价触及则按
   ``max(止损价, 开盘价)`` 成交；
3. **收盘**：按收盘价重估净值，记录 ``EquityPoint``；
4. **决策**：调用 ``strategy.on_bar(ctx)``，当天 OHLCV 已完整；此时下的
   ``when="close"`` 委托按当日收盘价立即成交，``when="next_open"`` 留到次日。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

import pandas as pd

from app.backtest.costs import DEFAULT_COST, TradeCost
from app.backtest.metrics import MetricsInput, compute_metrics
from app.market.scope import AssetRef, MarketScope
from app.strategy.api import Bar, Order, Strategy
from app.strategy.base import EquityPoint, PerformanceMetrics, StrategyResult, TradeRecord

_COLUMNS = ("open", "high", "low", "close", "volume", "amount")


@dataclass
class _Position:
    quantity: float
    entry_price: float
    entry_cost: float
    entry_date: str
    peak: float


@dataclass
class _Frame:
    dates: List[str]
    rows: Dict[str, Dict[str, float]]  # trade_date -> {open, high, low, close, ...}


class BarContext:
    """策略在 ``on_bar`` 里能看到的全部东西（只读 + 下单方法）。"""

    def __init__(self, engine: "UnifiedBacktest", trade_date: str, index: int) -> None:
        self._engine = engine
        self.trade_date = trade_date
        self.index = index

    # --- 区间与标的 ---------------------------------------------------
    @property
    def weekday(self) -> int:
        """交易日是周几：0=周一 … 4=周五。"""
        from datetime import datetime as _dt

        return _dt.strptime(self.trade_date, "%Y%m%d").weekday()

    @property
    def start_date(self) -> str:
        return self._engine.start_date

    @property
    def end_date(self) -> str:
        return self._engine.end_date

    @property
    def assets(self) -> List[str]:
        return list(self._engine.assets)

    @property
    def cash(self) -> float:
        return round(self._engine.cash, 6)

    @property
    def equity(self) -> float:
        return round(self._engine.equity(), 6)

    # --- 行情 ---------------------------------------------------------
    def _k(self, asset: Any) -> str:
        """把 ``"512100.SH"``、``"etf:512100.SH"``、``AssetRef`` 都归一成引擎内部 key。"""
        return self._engine.resolve(asset)

    def bar(self, asset: Any) -> Optional[Bar]:
        return self._engine.bar(self._k(asset), self.trade_date)

    def close(self, asset: Any) -> float:
        return self._engine.price(self._k(asset), self.trade_date, "close")

    def open(self, asset: Any) -> float:
        return self._engine.price(self._k(asset), self.trade_date, "open")

    def high(self, asset: Any) -> float:
        return self._engine.price(self._k(asset), self.trade_date, "high")

    def low(self, asset: Any) -> float:
        return self._engine.price(self._k(asset), self.trade_date, "low")

    def volume(self, asset: Any) -> float:
        return self._engine.price(self._k(asset), self.trade_date, "volume")

    def history(self, asset: Any, bars: Optional[int] = None) -> pd.DataFrame:
        """到**今天收盘为止**的日线（含今天），按日期升序。"""
        return self._engine.history(self._k(asset), self.trade_date, bars)

    # --- 持仓 ---------------------------------------------------------
    def in_position(self, asset: Any) -> bool:
        position = self._engine.positions.get(self._k(asset))
        return bool(position and position.quantity > 0)

    def position(self, asset: Any) -> float:
        position = self._engine.positions.get(self._k(asset))
        return round(position.quantity, 6) if position else 0.0

    def entry_price(self, asset: Any) -> float:
        position = self._engine.positions.get(self._k(asset))
        return position.entry_price if position else 0.0

    def entry_date(self, asset: Any) -> str:
        position = self._engine.positions.get(self._k(asset))
        return position.entry_date if position else ""

    def holding_days(self, asset: Any) -> int:
        position = self._engine.positions.get(self._k(asset))
        if not position:
            return 0
        return self._engine.bars_between(position.entry_date, self.trade_date)

    def peak(self, asset: Any) -> float:
        """持仓期间的最高价（含今天）。"""
        position = self._engine.positions.get(self._k(asset))
        return position.peak if position else 0.0

    def unrealized(self, asset: Any) -> float:
        key = self._k(asset)
        position = self._engine.positions.get(key)
        if not position or not position.entry_cost:
            return 0.0
        value = position.quantity * self._engine.price(key, self.trade_date, "close")
        return value / position.entry_cost - 1.0

    @property
    def positions(self) -> Dict[str, float]:
        return {k: round(v.quantity, 6) for k, v in self._engine.positions.items()}

    def tradable(self, asset: Any) -> bool:
        return self._engine.tradable(self._k(asset), self.trade_date)

    # --- 下单 ---------------------------------------------------------
    # --- 选股 ---------------------------------------------------------
    def screen(
        self,
        expression: str,
        *,
        universe: Any = "all_a",
        as_of: Optional[str] = None,
        order_by: Optional[str] = None,
        limit: Optional[int] = None,
        params: Optional[Dict[str, Any]] = None,
        exclude_st: bool = True,
        exclude_suspended: bool = True,
        tradable: bool = True,
        fields: Optional[List[str]] = None,
        boards: Optional[List[str]] = None,
        exclude_boards: Optional[List[str]] = None,
        preset: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """按 `as_of`（默认今天）做截面选股，返回记录数组（CONTRACT §11）。"""
        screener = getattr(self._engine, "screener", None)
        if screener is None:
            raise RuntimeError("本次回测没有配置选股器：请通过 /backtest/run 触发，或在 UnifiedBacktest(screener=...) 里注入")
        day = self.trade_date if as_of is None else as_of
        result = screener.screen(
            day,
            expression,
            universe=universe,
            order_by=order_by,
            limit=limit,
            params=params,
            exclude_st=exclude_st,
            exclude_suspended=exclude_suspended,
            tradable=tradable,
            fields=fields,
            boards=boards,
            exclude_boards=exclude_boards,
            preset=preset,
        )
        self._engine.screen_calls.append(
            {
                "as_of": result.as_of,
                "expression": expression,
                "preset": result.preset,
                "count": result.count,
                "universe": str(universe),
            }
        )
        for warning in result.warnings:
            self.warn(warning)
        return [row.to_dict() for row in result.rows]

    def allocate(
        self,
        rows: List[Dict[str, Any]],
        *,
        method: str = "equal",
        max_holdings: Optional[int] = None,
        max_weight: Optional[float] = None,
        min_weight: Optional[float] = None,
        keep_others: bool = False,
    ) -> Dict[str, float]:
        """把选股结果换算成目标权重（CONTRACT §11.4）。"""
        from app.screener.screen import allocate_weights

        weights = allocate_weights(
            rows,
            method=method,
            max_holdings=max_holdings,
            max_weight=max_weight,
            min_weight=min_weight,
        )
        if keep_others:
            equity = self.equity or 0.0
            if equity > 0:
                for asset, position in self._engine.positions.items():
                    if asset in weights:
                        continue
                    price = self.close(asset) or 0.0
                    if price > 0 and position.quantity > 0:
                        weights[asset] = position.quantity * price / equity
        return weights

    def target_weights(self, weights: Dict[Any, float], *, when: str = "next_open") -> None:
        """设定目标权重（0~1）。未列出的持仓会被清掉。"""
        normalized = {self._k(asset): float(weight) for asset, weight in weights.items()}
        self._engine.set_targets(self, normalized, when=when)

    def buy(
        self,
        asset: Any,
        *,
        weight: Optional[float] = None,
        quantity: Optional[float] = None,
        when: str = "next_open",
        reason: str = "signal",
        allow_limit_up: bool = False,
    ) -> None:
        self._engine.place(
            Order(
                asset=self._k(asset),
                side="buy",
                when=when,
                weight=weight,
                quantity=quantity,
                reason=reason,
                allow_limit_up=allow_limit_up,
            ),
            self,
        )

    def sell(
        self,
        asset: Any,
        *,
        weight: Optional[float] = None,
        quantity: Optional[float] = None,
        fraction: float = 1.0,
        when: str = "next_open",
        reason: str = "signal",
    ) -> None:
        key = self._k(asset)
        if quantity is None and weight is None:
            held = self.position(key)
            quantity = held * max(0.0, min(1.0, fraction))
        self._engine.place(
            Order(asset=key, side="sell", when=when, weight=weight, quantity=quantity, reason=reason),
            self,
        )

    def close_all(self, *, when: str = "next_open", reason: str = "signal") -> None:
        for asset in list(self._engine.positions):
            self.sell(asset, fraction=1.0, when=when, reason=reason)

    def stop(self, asset: Any, price: Optional[float]) -> None:
        """次日盘中止损价；``None`` 表示取消。"""
        self._engine.set_stop(self._k(asset), price)

    def cancel(self, asset: Any) -> None:
        """撤销该标的尚未成交的 ``next_open`` 委托。"""
        self._engine.cancel(self._k(asset))

    # --- 日志 ---------------------------------------------------------
    def log(self, *parts: Any) -> None:
        self._engine.notes.append(" ".join(str(p) for p in parts))

    def warn(self, message: str) -> None:
        self._engine.warnings.append(f"{self.trade_date} {message}")


class UnifiedBacktest:
    """把策略跑成一条净值曲线与一批成交记录。"""

    def __init__(
        self,
        *,
        initial_cash: float = 1_000_000.0,
        cost: Optional[TradeCost] = None,
        screener: Any = None,
    ) -> None:
        self.initial_cash = float(initial_cash)
        self.cost = cost or DEFAULT_COST
        self.screener = screener
        self.cash = self.initial_cash
        self.positions: Dict[str, _Position] = {}
        self.assets: Dict[str, AssetRef] = {}
        self.frames: Dict[str, _Frame] = {}
        self.dates: List[str] = []
        self.start_date = ""
        self.end_date = ""
        self.notes: List[str] = []
        self.warnings: List[str] = []
        self._pending: List[Order] = []
        self._stops: Dict[str, float] = {}
        self._targets: Dict[str, float] = {}
        self._trades: List[TradeRecord] = []
        self._round_trips: List[float] = []
        self._values: List[float] = []
        self._turnover_amount = 0.0
        self.screen_calls: List[Dict[str, Any]] = []
        self._held_days = 0
        self._lookup: Dict[str, str] = {}

    # --- 主流程 -------------------------------------------------------
    def run(
        self,
        strategy: Strategy,
        market_data: Dict[str, pd.DataFrame],
        scope: MarketScope,
        assets: Dict[str, AssetRef],
    ) -> StrategyResult:
        self.assets = dict(assets)
        self.frames = {key: _prepare_frame(frame) for key, frame in market_data.items() if _has_rows(frame)}
        if not self.frames:
            msg = "没有可用的行情数据（请先同步日线或检查标的代码）"
            raise ValueError(msg)
        self._lookup = _build_lookup(self.assets)

        self.dates = _trading_dates(self.frames, scope)
        if not self.dates:
            msg = "所选区间内没有交易日数据"
            raise ValueError(msg)
        self.start_date, self.end_date = self.dates[0], self.dates[-1]

        strategy.on_start(BarContext(self, self.start_date, 0))
        for index, trade_date in enumerate(self.dates):
            self._execute_pending(trade_date)
            self._check_stops(trade_date)
            ctx = BarContext(self, trade_date, index)
            strategy.on_bar(ctx)
            self._mark(trade_date)
        strategy.on_finish(BarContext(self, self.end_date, len(self.dates) - 1))

        # 收盘后仍未平的仓位按最后一天收盘价记账性平仓：否则「一笔没平」的
        # 策略会得到 trade_count=0 / win_rate=0，看起来像没交易过。
        self._liquidate(self.end_date)
        if self._values:
            self._values[-1] = self.equity(self.end_date)

        equity_curve = _equity_curve(self.dates, self._values)
        metrics = _metrics(equity_curve, self._round_trips, self._turnover_amount, self._held_days)
        return StrategyResult(
            strategy_name=getattr(strategy, "key", "") or strategy.__class__.__name__,
            scope=scope,
            payload={
                "engine": "unified",
                "initial_cash": self.initial_cash,
                "assets": {key: asset.model_dump(mode="json") for key, asset in self.assets.items()},
                "notes": self.notes[-50:],
                "warnings": self.warnings[-50:],
                "params": dict(getattr(strategy, "params", {})),
            },
            equity_curve=equity_curve,
            trades=self._trades,
            metrics=metrics,
        )

    # --- 标的归一化 ---------------------------------------------------
    def resolve(self, asset: Any) -> str:
        """把策略里写的标的换成引擎内部 key。

        接受 ``AssetRef``、``"etf:512100.SH"``（与 ``universe`` 同款）、
        ``"512100.SH"``、``"512100"``——写代码还是写代码都行。
        """
        if isinstance(asset, AssetRef):
            text = f"{asset.asset_type.value}:{asset.code}"
        else:
            text = str(asset).strip()
        key = self._lookup.get(text) or self._lookup.get(text.split(":")[-1])
        if not key:
            available = "、".join(sorted(self.assets))
            msg = f"标的 {text!r} 不在本次回测的 universe 里（可选：{available}）"
            raise ValueError(msg)
        return key

    # --- 委托 ---------------------------------------------------------
    def place(self, order: Order, ctx: BarContext) -> None:
        if order.when not in ("next_open", "close"):
            msg = f"不支持的 when={order.when!r}（只能是 next_open / close）"
            raise ValueError(msg)
        self._pending = [item for item in self._pending if not (item.asset == order.asset and order.when == "next_open")]
        if order.when == "close":
            self._fill(order, ctx.trade_date, "close")
            return
        self._pending.append(order)

    def set_targets(self, ctx: BarContext, weights: Dict[str, float], *, when: str) -> None:
        for asset, weight in weights.items():
            if asset not in self.frames:
                ctx.warn(f"目标权重里的标的不在行情数据中：{asset}")
                continue
            value = max(0.0, min(1.0, float(weight)))
            if value <= 0:
                self.place(Order(asset=asset, side="sell", when=when, weight=0.0), ctx)
            else:
                self.place(Order(asset=asset, side="buy", when=when, weight=value, reason="target"), ctx)
        for asset in list(self.positions):
            if asset not in weights:
                self.place(Order(asset=asset, side="sell", when=when, weight=0.0), ctx)

    def set_stop(self, asset: str, price: Optional[float]) -> None:
        if price is None or price <= 0:
            self._stops.pop(asset, None)
        else:
            self._stops[asset] = float(price)

    def cancel(self, asset: str) -> None:
        self._pending = [item for item in self._pending if item.asset != asset]

    # --- 撮合 ---------------------------------------------------------
    def _execute_pending(self, trade_date: str) -> None:
        pending, self._pending = self._pending, []
        for order in pending:
            self._fill(order, trade_date, "open")

    def _check_stops(self, trade_date: str) -> None:
        for asset, stop_price in list(self._stops.items()):
            position = self.positions.get(asset)
            row = self._row(asset, trade_date)
            if not position or row is None:
                continue
            low = row.get("low")
            open_price = row.get("open")
            if low is None or open_price is None or low > stop_price:
                continue
            price = max(stop_price, open_price)
            self._sell(asset, position.quantity, trade_date, price, reason="stop")
            self._stops.pop(asset, None)

    def _fill(self, order: Order, trade_date: str, timing: str) -> None:
        row = self._row(order.asset, trade_date)
        if row is None:
            if timing == "next_open":
                self._pending.append(order)  # 停牌/缺数据：顺延
            return
        fill_reason = order.reason
        if timing == "open":
            blocked = self.block_reason(order.asset, trade_date)
            if blocked is not None:
                can_open_limit_up = (
                    order.side == "buy" and bool(getattr(order, "allow_limit_up", False)) and blocked == "limit_up"
                )
                if not can_open_limit_up:
                    self._pending.append(order)
                    return
                fill_reason = "limit_up_open"
        price = row.get("open" if timing == "open" else "close")
        if not price:
            return
        equity = self.equity(trade_date, timing)
        position = self.positions.get(order.asset)
        held = position.quantity if position else 0.0
        current_value = held * price
        if order.side == "sell":
            if held <= 0:
                return
            if order.quantity is not None:
                quantity = min(held, float(order.quantity))
            elif order.weight is not None:
                quantity = min(held, max(0.0, current_value - equity * float(order.weight)) / price)
            else:
                quantity = held
            if quantity <= 0:
                return
            if quantity < held:
                quantity = self.cost.round_lots(quantity)
            if quantity <= 0:
                return
            self._sell(order.asset, quantity, trade_date, price, reason=fill_reason)
            return

        target_value = equity * float(order.weight) if order.weight is not None else (order.quantity or 0.0) * price
        delta = target_value - current_value
        if delta <= 0:
            if order.weight is not None and order.weight <= 0 and held > 0:
                self._sell(order.asset, held, trade_date, price, reason=order.reason)
            return
        fill = self.cost.buy_fill_price(price)
        quantity = self.cost.round_lots(delta / fill)
        quantity = min(quantity, self.cost.affordable_quantity(self.cash, fill))
        self._buy(order.asset, quantity, trade_date, price, reason=fill_reason)

    def _buy(self, asset: str, quantity: float, trade_date: str, price: float, *, reason: str) -> None:
        if quantity <= 0:
            return
        fill = self.cost.buy_fill_price(price)
        amount = fill * quantity
        fee = self.cost.buy_fee(amount)
        total = amount + fee
        if total > self.cash + 1e-6 or total <= 0:
            return
        self.cash -= total
        self._turnover_amount += amount
        position = self.positions.get(asset)
        if position:
            new_qty = position.quantity + quantity
            position.entry_cost += total
            position.entry_price = position.entry_cost / new_qty
            position.quantity = new_qty
            position.peak = max(position.peak, fill)
        else:
            self.positions[asset] = _Position(
                quantity=quantity, entry_price=fill, entry_cost=total, entry_date=trade_date, peak=fill
            )
        self._trades.append(
            TradeRecord(
                trade_date=trade_date,
                asset=self.assets[asset],
                side="buy",
                price=round(fill, 6),
                quantity=round(quantity, 6),
                amount=round(amount, 6),
                fee=round(fee, 6),
                reason=reason,
                cash_after=round(self.cash, 6),
                position_after=round(self.positions[asset].quantity, 6),
            )
        )

    def _sell(self, asset: str, quantity: float, trade_date: str, price: float, *, reason: str) -> None:
        position = self.positions.get(asset)
        if not position or quantity <= 0:
            return
        quantity = min(quantity, position.quantity)
        fill = self.cost.sell_fill_price(price)
        amount = fill * quantity
        fee = self.cost.sell_fee(amount)
        proceeds = amount - fee
        cost_basis = position.entry_cost * (quantity / position.quantity) if position.quantity else 0.0
        pnl = proceeds - cost_basis
        if cost_basis:
            self._round_trips.append(round(proceeds / cost_basis - 1, 10))
        self.cash += proceeds
        self._turnover_amount += amount
        position.quantity -= quantity
        position.entry_cost -= cost_basis
        if position.quantity <= 1e-9:
            self.positions.pop(asset, None)
        self._trades.append(
            TradeRecord(
                trade_date=trade_date,
                asset=self.assets[asset],
                side="sell",
                price=round(fill, 6),
                quantity=round(quantity, 6),
                amount=round(amount, 6),
                fee=round(fee, 6),
                reason=reason,
                cash_after=round(self.cash, 6),
                position_after=round(self.positions[asset].quantity, 6) if asset in self.positions else 0.0,
                pnl=round(pnl, 6),
            )
        )

    # --- 估值 ---------------------------------------------------------
    def equity(self, trade_date: Optional[str] = None, timing: str = "close") -> float:
        total = self.cash
        field_name = "open" if timing == "open" else "close"
        for asset, position in self.positions.items():
            row = self._row(asset, trade_date) if trade_date else None
            price = (row or {}).get(field_name) or self._last_price(asset, trade_date, field_name)
            if price:
                total += position.quantity * price
        return total

    def _mark(self, trade_date: str) -> None:
        for asset, position in self.positions.items():
            row = self._row(asset, trade_date)
            if row and row.get("high"):
                position.peak = max(position.peak, float(row["high"]))
        if self.positions:
            self._held_days += 1
        self._values.append(self.equity(trade_date))

    def _liquidate(self, trade_date: str) -> None:
        """期末按收盘价把剩余仓位记账性平掉（``reason="eod"``）。"""
        for asset in list(self.positions):
            quantity = self.positions[asset].quantity
            price = self.price(asset, trade_date, "close")
            if quantity > 0 and price:
                self._sell(asset, quantity, trade_date, price, reason="eod")

    # --- 数据访问 -----------------------------------------------------
    def _row(self, asset: str, trade_date: str) -> Optional[Dict[str, float]]:
        frame = self.frames.get(asset)
        if not frame:
            return None
        return frame.rows.get(trade_date)

    def _last_price(self, asset: str, trade_date: Optional[str], field_name: str = "close") -> float:
        frame = self.frames.get(asset)
        if not frame:
            return 0.0
        dates = frame.dates
        limit = trade_date or self.end_date or ""
        for date in reversed(dates):
            if date <= limit:
                row = frame.rows.get(date) or {}
                value = row.get(field_name) or row.get("close")
                return float(value or 0.0)
        return 0.0

    def price(self, asset: str, trade_date: str, field_name: str) -> float:
        row = self._row(asset, trade_date)
        if not row:
            return self._last_price(asset, trade_date, field_name)
        return float(row.get(field_name) or 0.0)

    def bar(self, asset: str, trade_date: str) -> Optional[Bar]:
        row = self._row(asset, trade_date)
        if not row:
            return None
        index = self.frames[asset].dates.index(trade_date)
        prev_close = 0.0
        if index > 0:
            prev_close = float(self.frames[asset].rows[self.frames[asset].dates[index - 1]].get("close") or 0.0)
        return Bar(
            trade_date=trade_date,
            open=float(row.get("open") or 0.0),
            high=float(row.get("high") or 0.0),
            low=float(row.get("low") or 0.0),
            close=float(row.get("close") or 0.0),
            volume=float(row.get("volume") or 0.0),
            amount=float(row.get("amount") or 0.0),
            prev_close=prev_close,
        )

    def history(self, asset: str, trade_date: str, bars: Optional[int] = None) -> pd.DataFrame:
        frame = self.frames.get(asset)
        if not frame:
            return pd.DataFrame(columns=list(_COLUMNS))
        dates = [d for d in frame.dates if d <= trade_date]
        if bars:
            dates = dates[-int(bars) :]
        rows = [{"trade_date": d, **frame.rows[d]} for d in dates]
        return pd.DataFrame(rows, columns=["trade_date", *_COLUMNS])

    def block_reason(self, asset: str, trade_date: str) -> Optional[str]:
        """返回不能交易的原因：``suspended`` / ``limit_up`` / ``limit_down`` / ``None``。"""
        row = self._row(asset, trade_date)
        if row is None:
            return "suspended"
        volume = row.get("volume")
        if volume is not None and float(volume) <= 0:
            return "suspended"
        high, low = row.get("high"), row.get("low")
        if high and low and abs(float(high) - float(low)) < 1e-9:
            prev = self._prev_close(asset, trade_date)
            if prev:
                change = float(high) / prev - 1
                if change >= 0.095:
                    return "limit_up"
                if change <= -0.095:
                    return "limit_down"
        return None

    def tradable(self, asset: str, trade_date: str) -> bool:
        return self.block_reason(asset, trade_date) is None

    def _prev_close(self, asset: str, trade_date: str) -> float:
        frame = self.frames.get(asset)
        if not frame:
            return 0.0
        dates = frame.dates
        if trade_date not in dates:
            return 0.0
        index = dates.index(trade_date)
        if index == 0:
            return 0.0
        return float(frame.rows[dates[index - 1]].get("close") or 0.0)

    def bars_between(self, start_date: str, end_date: str) -> int:
        if not start_date:
            return 0
        return sum(1 for d in self.dates if start_date <= d <= end_date)


# ---------------------------------------------------------------- helpers
def _has_rows(frame: Optional[pd.DataFrame]) -> bool:
    return frame is not None and not frame.empty and "trade_date" in frame.columns


def _prepare_frame(frame: pd.DataFrame) -> _Frame:
    data = frame.copy()
    data["trade_date"] = data["trade_date"].astype(str)
    data = data.sort_values("trade_date").drop_duplicates("trade_date", keep="last")
    rows: Dict[str, Dict[str, float]] = {}
    for row in data.itertuples(index=False):
        record: Dict[str, float] = {}
        for name in _COLUMNS:
            value = getattr(row, name, None)
            if value is not None and not (isinstance(value, float) and pd.isna(value)):
                record[name] = float(value)
        rows[str(row.trade_date)] = record
    return _Frame(dates=sorted(rows), rows=rows)


def _trading_dates(frames: Dict[str, _Frame], scope: MarketScope) -> List[str]:
    dates = sorted({date for frame in frames.values() for date in frame.dates})
    return [d for d in dates if _in_scope(d, scope)]


def _in_scope(date: str, scope: MarketScope) -> bool:
    if scope.start_date and date < scope.start_date:
        return False
    if scope.end_date and date > scope.end_date:
        return False
    return True


def _equity_curve(dates: List[str], values: List[float]) -> List[EquityPoint]:
    curve: List[EquityPoint] = []
    peak = values[0] if values else 0.0
    start = values[0] if values else 0.0
    for date, value in zip(dates, values):
        peak = max(peak, value)
        drawdown = (value / peak - 1.0) if peak else 0.0
        curve.append(
            EquityPoint(
                trade_date=date,
                value=round(value, 6),
                return_rate=round(value / start - 1, 10) if start else 0.0,
                drawdown=round(drawdown, 10),
            )
        )
    return curve


def _build_lookup(assets: Dict[str, AssetRef]) -> Dict[str, str]:
    """key / 纯代码 / type:code 三种写法都指到同一个内部 key。"""
    lookup: Dict[str, str] = {}
    for key, asset in assets.items():
        lookup[key] = key
        lookup[asset.code] = key
        lookup[f"{asset.asset_type.value}:{asset.code}"] = key
    return lookup


def _metrics(
    curve: List[EquityPoint], round_trips: List[float], turnover_amount: float, held_days: int
) -> PerformanceMetrics:
    if not curve:
        return PerformanceMetrics()
    values = [point.value for point in curve]
    exposure = held_days / len(values) if values else 0.0
    turnover = turnover_amount / (sum(values) / len(values)) if values else 0.0

    raw = compute_metrics(
        MetricsInput(
            values=values,
            round_trip_returns=round_trips,
            exposure=round(exposure, 10),
            turnover=round(turnover, 10),
        )
    )
    return PerformanceMetrics(**raw)


__all__ = ["BarContext", "UnifiedBacktest"]
