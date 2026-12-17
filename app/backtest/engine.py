"""The sole event loop, execution path and accounting implementation."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from math import isfinite
from typing import Any, Callable, Mapping

import pandas as pd

from app.universe.timeline import UniverseClock
from app.backtest.account import Account
from app.backtest.context import StrategyContext
from app.backtest.costs import TradeCost
from app.backtest.data import DataRequirements, EngineData, EventTime, normalize_daily_date
from app.backtest.memory import price_cache_budget
from app.backtest.metrics import MetricsInput, compute_metrics
from app.backtest.execution_model import AccountView, DailyOhlcExactModel, ExecutionProposal, MarketView
from app.backtest.orders import ExecutionPolicy, ExecutionTiming, FillView, Order, OrderView, TimeInForce, serialize_execution_policy
from app.backtest.results_models import EquityPoint, PerformanceMetrics, StrategyResult, TradeRecord
from app.backtest.strategy import DecisionStrategy
from app.market.scope import AssetRef, Frequency, MarketScope

DEFAULT_INITIAL_CASH = 1_000_000.0
_REQUIRED_BAR_COLUMNS = ("trade_date", "open", "high", "low", "close")


@dataclass
class _Frame:
    dates: tuple[str, ...]
    source: pd.DataFrame
    columns: tuple[str, ...]
    row_cache: dict[str, dict[str, Any]] = field(default_factory=dict)

    def window(self, start: int, end: int, fields: tuple[str, ...]) -> pd.DataFrame:
        """Only copy the declared columns and visible rows. Preserve nullable dtypes."""
        data = {name: self.source[name].array[start:end] for name in ("trade_date", *fields)}
        return pd.DataFrame(data, copy=True)

    def row(self, date: str) -> dict[str, Any] | None:
        cached = self.row_cache.get(date)
        if cached is not None:
            return cached
        position = bisect_left(self.dates, date)
        if position >= len(self.dates) or self.dates[position] != date:
            return None
        row = self.source.iloc[position].to_dict()
        self.row_cache[date] = row
        return row


@dataclass
class _CloseIndex:
    dates: list[str] = field(default_factory=list)
    prices: list[float] = field(default_factory=list)
    processed: int = 0


@dataclass
class _TargetBatch:
    book_id: str
    weights: dict[str, float]
    reason: str
    cancelled: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class _QueuedOrder:
    intent: Order
    batch_id: int


@dataclass
class _OrderRecord:
    order_id: str
    parent_order_id: str | None
    intent: Order | None
    asset: str | None
    book_id: str
    side: str
    order_type: str
    timing: ExecutionTiming
    tif: TimeInForce
    reason: str
    requested_quantity: float | None
    remaining_quantity: float | None
    submitted_at: EventTime
    updated_at: EventTime
    sequence: int
    eligible_index: int
    eligible_phase: str
    callback_batch: int
    status: str = "submitted"
    status_reason: str | None = None
    filled_quantity: float = 0.0
    active: bool = True
    weights: dict[str, float] | None = None
    children: list[str] = field(default_factory=list)
    target_expanded: bool = False
    allow_odd_lot: bool = False
    pending_events: list[tuple[OrderView, FillView | None]] = field(default_factory=list)

    def view(self) -> OrderView:
        return OrderView(
            order_id=self.order_id,
            parent_order_id=self.parent_order_id,
            asset=self.asset,
            book_id=self.book_id,
            side=self.side,
            order_type=self.order_type,
            status=self.status,
            timing=self.timing,
            tif=self.tif,
            requested_quantity=self.requested_quantity,
            filled_quantity=self.filled_quantity,
            remaining_quantity=self.remaining_quantity,
            reason=self.reason,
            status_reason=self.status_reason,
            submitted_at=self.submitted_at,
            updated_at=self.updated_at,
            weights=self.weights,
        )


@dataclass(frozen=True)
class _RowGroup:
    original_rows: tuple[int, ...] | range
    sorted_dates: tuple[str, ...]
    sorted_rows: tuple[int, ...]
    first_duplicate_date: str | None


@dataclass(frozen=True)
class _FeatureIndex:
    frame: pd.DataFrame
    asset_column: str | None
    all_rows: _RowGroup
    by_asset: dict[str, _RowGroup]


@dataclass(frozen=True)
class _SelectionIndex:
    frame: pd.DataFrame
    rows_by_date: dict[str, tuple[int, ...]]


class BacktestEngine:
    """Run decision callbacks through one deterministic, book-aware ledger."""

    def run(
        self,
        strategy: DecisionStrategy,
        data: EngineData,
        scope: MarketScope,
        *,
        initial_cash: float = DEFAULT_INITIAL_CASH,
        execution_policy: ExecutionPolicy | None = None,
        progress: Callable[[int, int | None, str], None] | None = None,
    ) -> StrategyResult:
        if not isinstance(strategy, DecisionStrategy):
            raise TypeError("strategy must be a DecisionStrategy")
        if "execution_policy" in vars(strategy) or any(
            "execution_policy" in base.__dict__ for base in type(strategy).__mro__
        ):
            raise ValueError(
                "Strategy execution_policy() is no longer supported; move execution settings to the engine environment and declare books()"
            )
        if not isinstance(data, EngineData):
            raise TypeError("data must be EngineData")
        if not isinstance(scope, MarketScope):
            raise TypeError("scope must be MarketScope")
        if scope.frequency != Frequency.DAILY:
            raise ValueError("BacktestEngine currently supports daily frequency only")
        if not isfinite(float(initial_cash)) or initial_cash < 0:
            raise ValueError("initial_cash must be nonnegative and finite")
        requirements = strategy.requirements()
        if not isinstance(requirements, DataRequirements):
            raise TypeError("strategy.requirements() must return DataRequirements")
        if requirements.universe not in {"explicit", "all_a"}:
            raise ValueError("universe must be 'explicit' or 'all_a'")

        if requirements.warmup_bars < 0:
            raise ValueError("warmup_bars must be nonnegative")
        if any(not name for name in (*requirements.series, *requirements.features)):
            raise ValueError("series and feature names must not be empty")
        if execution_policy is None:
            raise ValueError("execution_policy is required; resolve the engine environment before running the engine")
        policy = execution_policy
        if not isinstance(policy, ExecutionPolicy):
            raise TypeError("execution_policy must be ExecutionPolicy")
        declared_books = strategy.books()
        if not isinstance(declared_books, tuple):
            raise TypeError("DecisionStrategy.books() must return a tuple of BookSpec values")
        declared_policy = replace(policy, books=declared_books)
        if declared_policy.books != policy.books:
            raise ValueError("strategy_books_changed: strategy books() do not match the execution policy books")
        if progress is not None:
            progress(0, None, "准备：校验回测输入")
        self._initialize(strategy, data, scope, requirements, float(initial_cash), policy, progress=progress)
        if progress is not None:
            progress(0, len(self.dates), "计算：准备开始")
        self._run_callbacks(progress=progress)
        if progress is not None:
            progress(len(self.dates), len(self.dates), "计算：整理结果")
        return self._build_result()

    def _initialize(
        self,
        strategy: DecisionStrategy,
        data: EngineData,
        scope: MarketScope,
        requirements: DataRequirements,
        initial_cash: float,
        policy: ExecutionPolicy,
        *,
        progress: Callable[[int, int | None, str], None] | None = None,
    ) -> None:
        self.strategy = strategy
        self.data = data
        self.universes = UniverseClock(data.references)
        self.scope = scope
        self.requirements = requirements
        self.initial_cash = initial_cash
        self.policy = policy
        self._progress = progress
        self.cost: TradeCost = policy.cost
        requested_assets = {asset.key: asset for asset in scope.assets}
        scope_keys = set(requested_assets)
        declared_assets = set(requirements.assets)
        if declared_assets - scope_keys:
            undeclared = declared_assets - scope_keys
            raise ValueError(f"declared assets are outside scope: {', '.join(sorted(undeclared))}")
        permitted_assets = scope_keys & declared_assets if declared_assets else scope_keys
        frame_items = [
            (key, frame)
            for key, frame in data.bars.items()
            if key in permitted_assets and _has_rows(frame)
        ]
        prepared_frames: dict[str, _Frame] = {}
        if progress is not None:
            progress(0, None, f"准备：标准化行情 0/{len(frame_items)} 资产")
        for index, (key, frame) in enumerate(frame_items, start=1):
            if data.bar_source is None:
                prepared_frames[key] = _prepare_frame(frame, key)
            else:
                # The provider already validated, sorted and clipped this calendar.
                prepared_frames[key] = _Frame(tuple(frame["trade_date"]), frame, ("trade_date",))
            if progress is not None:
                progress(0, None, f"准备：标准化行情 {index}/{len(frame_items)} 资产")
        if not prepared_frames:
            raise ValueError("EngineData has no usable daily bars inside the effective scope")
        self.assets = {key: requested_assets[key] for key in prepared_frames}
        self._lookup: dict[str, str] = {}
        for key, asset in self.assets.items():
            self._lookup[key] = key
            self._lookup[asset.code] = key
            self._lookup[f"{asset.asset_type.value}:{asset.code}"] = key
        self.scope = MarketScope(
            assets=list(self.assets.values()),
            start_date=scope.start_date,
            end_date=scope.end_date,
            frequency=scope.frequency,
            adjust=scope.adjust,
        )
        if progress is not None:
            progress(0, None, "准备：汇总交易日期")
        unique_dates: set[str] = set()
        for frame in prepared_frames.values():
            unique_dates.update(frame.dates)
        scope_dates = sorted(date for date in unique_dates if _in_scope(date, scope))
        if not scope_dates:
            raise ValueError("no daily bars fall inside the requested scope")
        first_execution_date = scope_dates[0]
        self.frames: dict[str, _Frame] = {}
        self._price_cache: OrderedDict[str, _Frame] = OrderedDict()
        self._price_sizes: dict[str, int] = {}
        self._price_bytes = 0
        self.price_budget = price_cache_budget() if data.bar_source is not None else 0
        self.price_loads = 0
        for index, (key, frame) in enumerate(prepared_frames.items(), start=1):
            self.frames[key] = _trim_warmup(frame, first_execution_date, requirements.bar_warmup)
            if progress is not None:
                progress(0, None, f"准备：裁剪行情 {index}/{len(prepared_frames)} 资产")
        self.series = {
            name: _trim_series(series, first_execution_date, requirements.warmup_bars)
            for name, series in data.series.items()
        }
        self._series_sorted = {
            name: series.index.is_monotonic_increasing for name, series in self.series.items()
        }
        self._feature_snapshots: dict[str, pd.DataFrame] = {}
        self._feature_indexes: dict[str, _FeatureIndex] = {}
        feature_items = list(data.features.items())
        if progress is not None:
            progress(0, None, f"准备：特征快照 0/{len(feature_items)}")
        for index, (name, frame) in enumerate(feature_items, start=1):
            snapshot = _prepare_feature_snapshot(frame)
            if snapshot is not None:
                self._feature_snapshots[name] = snapshot
            if progress is not None:
                progress(0, None, f"准备：特征快照 {index}/{len(feature_items)}")
        self._selection_indexes = {}
        selection_items = list(data.selections.items())
        if progress is not None:
            progress(0, None, f"准备：建立选股索引 0/{len(selection_items)}")
        for index, (name, frame) in enumerate(selection_items, start=1):
            selection_index = _build_selection_index(frame)
            if selection_index is not None:
                self._selection_indexes[name] = selection_index
            if progress is not None:
                progress(0, None, f"准备：建立选股索引 {index}/{len(selection_items)}")
        if progress is not None:
            progress(0, None, "准备：生成回测日期序列")
        unique_dates.clear()
        for frame in self.frames.values():
            unique_dates.update(frame.dates)
        self.all_dates = sorted(unique_dates)
        self.dates = [date for date in self.all_dates if _in_scope(date, scope)]
        self._date_index = {date: index for index, date in enumerate(self.dates)}
        self.start_date = self.dates[0]
        self.end_date = self.dates[-1]
        allocations = tuple((book.book_id, book.weight) for book in policy.books)
        self.account = Account(initial_cash, allocations)
        self._book_ids = {book.book_id for book in policy.books}
        self._pending_orders: list[_QueuedOrder] = []
        self._target_batches: dict[str, _TargetBatch] = {}
        self._stops: dict[tuple[str, str], float] = {}
        self._batch_sequence = 0
        self._active_batch_id: int | None = None
        self._orders: dict[str, _OrderRecord] = {}
        self._active_order_ids: set[str] = set()
        self._pending_order_event_ids: set[str] = set()
        self._order_sequence = 0
        self._event_sequence = 0
        self._current_index = 0
        self._current_trade_date = self.start_date
        self._phase = "start"
        self._readonly = False
        self._model = DailyOhlcExactModel()
        self._max_phase_events = 10_000
        self._phase_attempted: dict[str, set[str]] = {}
        self._settlement_queue: dict[int, list[tuple[str, str, float]]] = {}
        self._terminal_order_ids: set[str] = set()
        self._trades: list[TradeRecord] = []
        self._round_trips: list[float] = []
        self._equity_points: list[EquityPoint] = []
        self._account_snapshots: list[dict[str, object]] = []
        self._held_days = 0
        self._turnover_amount = 0.0
        self._notes: list[str] = []
        self._warnings: list[str] = []
        self._screen_calls: list[dict[str, Any]] = []
        self._session_market_prices: dict[str, float] = {}
        self._session_market_loaded: set[str] = set()
        self._session_price_phase = "start"
        self._close_indexes: dict[str, _CloseIndex] = {}
        self._first_as_of = _previous_global_date(self.all_dates, self.start_date)
        self._session_previous_date = self._first_as_of

    def _run_callbacks(
        self,
        *,
        progress: Callable[[int, int | None, str], None] | None = None,
    ) -> None:
        self._phase = "start"
        self._phase_attempted = {"start": set()}
        self._current_index = 0
        self._current_trade_date = self.start_date
        self._run_decision_callback(
            self.strategy.on_start,
            self._new_context(self.start_date, self._first_as_of, "start"),
        )
        self._drain_phase("start")

        for index, trade_date in enumerate(self.dates):
            self._current_index = index
            self._phase_attempted = {"open": set(), "intrabar": set(), "close": set()}
            self._current_trade_date = trade_date
            self._phase = "open"
            self._begin_market_session(trade_date)
            previous = self._session_previous_date
            if self.data.references.pools:
                for change in self.universes.advance(trade_date):
                    self._run_decision_callback(
                        self.strategy.on_universe_changed,
                        self._new_context(trade_date, previous, "open"), change,
                    )
            self._drain_phase("open")
            self._run_decision_callback(
                self.strategy.on_open,
                self._new_context(trade_date, previous, "open"),
            )
            self._drain_phase("open")

            self._phase = "intrabar"
            self._check_stops(trade_date)

            self._phase = "close"
            self._publish_close(trade_date)
            self._drain_phase("close")
            self._run_decision_callback(
                self.strategy.on_close,
                self._new_context(trade_date, trade_date, "close"),
            )
            self._drain_phase("close")
            self._expire_day_orders(index, trade_date)
            self._drain_phase("close")
            if index == len(self.dates) - 1:
                self._readonly = True
                self._finalize_pending_orders()
                self._drain_phase("close")
                if self.policy.terminal == "liquidate":
                    self._submit_terminal_liquidations()
                    self._drain_phase("close")
                    self._expire_terminal_remainders()
                    self._drain_phase("close")
            self._mark(trade_date)
            if progress is not None:
                progress(index + 1, len(self.dates), f"计算：{trade_date}")

        self._readonly = True
        self._phase = "finish"
        self._run_decision_callback(
            self.strategy.on_finish,
            self._new_context(self.end_date, self.end_date, "finish"),
        )

    def _run_decision_callback(self, callback: Any, context: StrategyContext, *args: Any) -> None:
        self._batch_sequence += 1
        self._active_batch_id = self._batch_sequence
        try:
            self._report_strategy_callback_progress("开始")
            callback(context, *args)
            self._report_strategy_callback_progress("完成")
        finally:
            self._active_batch_id = None

    def _report_strategy_callback_progress(self, status: str) -> None:
        if self._progress is None:
            return
        done = len(self.dates) if self._phase == "finish" else self._current_index
        self._progress(
            done,
            len(self.dates),
            f"计算：{self._current_trade_date} 策略回调{status}",
        )

    def _next_event_time(self, trade_date: str | None = None, phase: str | None = None) -> EventTime:
        self._event_sequence += 1
        return EventTime(trade_date or self._current_trade_date, phase or self._phase, self._event_sequence)

    def _new_context(self, trade_date: str, as_of: str | None, phase: str) -> StrategyContext:
        return StrategyContext(self, trade_date, as_of, phase, self._next_event_time(trade_date, phase))

    def _dispatch_order_update(self, record: _OrderRecord, view: OrderView, fill: FillView | None = None) -> None:
        phase = self._phase
        trade_date = self._current_trade_date
        as_of = self._context_cutoff(trade_date, phase)
        context = self._new_context(trade_date, as_of, phase)
        self._run_decision_callback(self.strategy.on_order, context, view)
        if fill is not None:
            context = self._new_context(trade_date, as_of, phase)
            self._run_decision_callback(self.strategy.on_fill, context, fill)

    def _context_cutoff(self, trade_date: str, phase: str) -> str | None:
        if phase in {"start", "open", "intrabar"}:
            if trade_date == self._current_trade_date:
                return self._session_previous_date
            return _previous_global_date(self.all_dates, trade_date)
        return trade_date if phase == "close" else self.end_date

    def _queue_order_event(self, record: _OrderRecord, fill: FillView | None = None) -> None:
        record.pending_events.append((record.view(), fill))
        self._pending_order_event_ids.add(record.order_id)

    def _set_order_status(self, record: _OrderRecord, status: str, reason: str | None = None, fill: FillView | None = None) -> None:
        record.status = status
        record.status_reason = reason
        record.updated_at = self._next_event_time()
        if status in {"filled", "canceled", "rejected", "expired"}:
            record.active = False
            self._active_order_ids.discard(record.order_id)
        else:
            record.active = True
            self._active_order_ids.add(record.order_id)
        self._queue_order_event(record, fill)

    def _drain_order_events(self, order_ids: list[str], event_budget: list[int]) -> None:
        for order_id in order_ids:
            record = self._orders.get(order_id)
            if record is None:
                continue
            while record.pending_events:
                event_budget[0] += 1
                if event_budget[0] > self._max_phase_events:
                    raise RuntimeError("execution phase event limit exceeded; possible callback cycle")
                view, fill = record.pending_events.pop(0)
                if not record.pending_events:
                    self._pending_order_event_ids.discard(order_id)
                self._dispatch_order_update(record, view, fill)
                if view.status == "submitted" and record.active and record.status == "submitted":
                    self._set_order_status(record, "accepted")

    def _drain_phase(self, phase: str) -> None:
        event_budget = [0]
        attempted = self._phase_attempted.setdefault(phase, set())
        while True:
            pending_ids = sorted(
                (order_id for order_id in self._pending_order_event_ids if order_id in self._orders),
                key=lambda order_id: self._orders[order_id].pending_events[0][0].updated_at.sequence
                if self._orders[order_id].pending_events else self._orders[order_id].sequence,
            )
            candidate_ids = sorted(
                (
                    order_id for order_id in self._active_order_ids
                    if order_id not in attempted
                    and self._orders[order_id].eligible_phase == phase
                    and self._current_index >= self._orders[order_id].eligible_index
                ),
                key=lambda order_id: self._orders[order_id].sequence,
            )
            if not pending_ids and not candidate_ids:
                return
            if pending_ids:
                self._drain_order_events(pending_ids, event_budget)
            if not candidate_ids or phase == "start":
                continue
            candidates = [self._orders[order_id] for order_id in candidate_ids if self._orders[order_id].active]
            if not candidates:
                continue
            batch_equity = {book_id: self.account.equity(book_id) for book_id in self._book_ids}
            for parent in list(candidates):
                if parent.order_type == "target" and not parent.target_expanded:
                    self._expand_target(parent, batch_equity, candidates)
            child_ids = [record.order_id for record in candidates if record.pending_events]
            if child_ids:
                self._drain_order_events(child_ids, event_budget)
            candidates = [record for record in candidates if record.active and record.status in {"accepted", "partially_filled"}]
            candidates.sort(key=lambda record: (0 if record.side == "sell" else 1, record.sequence))
            for record in candidates:
                if not record.active:
                    continue
                attempted.add(record.order_id)
                event_budget[0] += 1
                if event_budget[0] > self._max_phase_events:
                    raise RuntimeError("execution phase event limit exceeded; possible callback cycle")
                self._attempt_order(record, batch_equity)
                pending_after_fill = sorted(
                    (order_id for order_id in self._pending_order_event_ids if order_id in self._orders),
                    key=lambda order_id: self._orders[order_id].pending_events[0][0].updated_at.sequence
                    if self._orders[order_id].pending_events else self._orders[order_id].sequence,
                )
                if pending_after_fill:
                    self._drain_order_events(pending_after_fill, event_budget)

    def _expand_target(self, parent: _OrderRecord, batch_equity: dict[str, float], candidates: list[_OrderRecord]) -> None:
        assets = sorted({asset for book, asset in self.account.positions if book == parent.book_id} | set(parent.weights or {}))
        prices: dict[str, float] = {}
        for asset in assets:
            position = self.account.position_record(asset, parent.book_id)
            raw_price = self._phase_price(asset, parent.eligible_phase)
            if raw_price is None:
                if position is not None or (parent.weights or {}).get(asset, 0.0) > 0:
                    if self.policy.missing_bar == "reject":
                        self._set_order_status(parent, "rejected", "missing_bar")
                        self._refresh_target_parent(parent)
                    else:
                        self._set_order_status(parent, "accepted", "missing_bar")
                    return
                continue
            prices[asset] = raw_price

        new_children: list[_OrderRecord] = []
        for asset in assets:
            raw_price = prices.get(asset)
            if raw_price is None:
                continue
            position = self.account.position_record(asset, parent.book_id)
            current_value = position.quantity * raw_price if position else 0.0
            target_value = batch_equity[parent.book_id] * (parent.weights or {}).get(asset, 0.0)
            delta = target_value - current_value
            if abs(delta) <= 1e-8:
                continue
            side = "sell" if delta < 0 else "buy"
            qty = abs(delta) / raw_price
            intent = Order(
                asset, side, book_id=parent.book_id, quantity=qty, reason=parent.reason,
                timing=parent.timing, tif=parent.tif,
            )
            child = self._create_order_record(
                intent, parent.callback_batch, parent_order_id=parent.order_id,
                eligible_index=parent.eligible_index, eligible_phase=parent.eligible_phase,
            )
            parent.children.append(child.order_id)
            new_children.append(child)
        parent.target_expanded = True
        if not new_children:
            self._set_order_status(parent, "filled", None)
            self._refresh_target_parent(parent)
            return
        candidates.extend(new_children)
    def _attempt_order(self, record: _OrderRecord, batch_equity: dict[str, float]) -> None:
        if record.order_type == "target":
            return
        if record.order_type == "stop" and self.account.position_record(record.asset or "", record.book_id) is None:
            self._set_order_status(record, "accepted", "no_position")
            return
        market = self._market_view(record)
        position = self.account.position_record(record.asset or "", record.book_id)
        account_view = AccountView(
            cash=self.account.cash(record.book_id),
            position_quantity=position.quantity if position else 0.0,
            sellable_quantity=position.sellable_quantity if position else 0.0,
        )
        requested = self._requested_quantity(record, market.price, batch_equity[record.book_id], position)
        if record.requested_quantity is None and requested is not None:
            record.requested_quantity = requested
            record.remaining_quantity = requested
        if record.remaining_quantity is not None:
            requested = record.remaining_quantity
        proposal = self._model.evaluate(
            record.intent, market, account_view, self.policy,
            fee_rate=self._fee_rate(record.side, self._current_trade_date),
            requested_quantity=requested,
            allow_odd_lot=record.allow_odd_lot or record.order_type == "stop" or record.order_type == "terminal",
        )
        if proposal.action == "wait":
            self._set_order_status(record, record.status, proposal.reason)
            return
        if proposal.action == "reject":
            self._set_order_status(record, "rejected", proposal.reason)
            self._refresh_target_parent_for(record)
            return
        fill = self._commit_proposal(record, proposal)
        if fill is None:
            self._set_order_status(record, "rejected", "ledger_rejected")
            self._refresh_target_parent_for(record)
            return
        record.filled_quantity += fill.quantity
        record.remaining_quantity = max(0.0, (record.requested_quantity or fill.quantity) - record.filled_quantity)
        resized = proposal.reason == "cash_resized" and record.remaining_quantity > 1e-9
        if record.remaining_quantity <= 1e-9:
            self._set_order_status(record, "filled", None, fill)
        elif resized:
            self._set_order_status(record, "partially_filled", "cash_resized", fill)
            self._set_order_status(record, "canceled", "cash_unfunded")
        else:
            self._set_order_status(record, "partially_filled", proposal.reason or "remaining_quantity", fill)
        self._refresh_target_parent_for(record)

    def _commit_proposal(self, record: _OrderRecord, proposal: ExecutionProposal) -> FillView | None:
        asset = record.asset
        if asset is None or proposal.price is None or proposal.quantity <= 0:
            return None
        amount = proposal.price * proposal.quantity
        if record.side == "buy":
            try:
                position = self.account.buy(
                    self.assets[asset], record.book_id, self._current_trade_date,
                    proposal.price, proposal.quantity, proposal.fee,
                )
            except ValueError:
                return None
            if self.policy.settlement == "T1":
                position.sellable_quantity = max(0.0, position.sellable_quantity - proposal.quantity)
                self._settlement_queue.setdefault(self._current_index + 1, []).append(
                    (record.book_id, asset, proposal.quantity)
                )
            remaining = position.quantity
            pnl = None
        else:
            position_after, pnl, trip_return = self.account.sell(
                asset, record.book_id, proposal.quantity, proposal.price, proposal.fee
            )
            if trip_return is not None:
                self._round_trips.append(trip_return)
            remaining = position_after.quantity if position_after else 0.0
            self._clear_stop_if_flat(record.book_id, asset, skip_order_id=record.order_id if record.order_type == "stop" else None)
        self._turnover_amount += amount
        if record.order_type == "stop":
            self._set_session_market_price(asset, proposal.price)
        fill = FillView(
            asset=asset,
            book_id=record.book_id,
            side=record.side,
            trade_date=self._current_trade_date,
            price=proposal.price,
            quantity=proposal.quantity,
            fee=proposal.fee,
            reason=record.reason,
            position_after=remaining,
            order_id=record.order_id,
            parent_order_id=record.parent_order_id,
            event_time=self._next_event_time(),
        )
        self._record_trade(asset, record.book_id, self._current_trade_date, fill, amount, pnl)
        return fill

    def _requested_quantity(self, record: _OrderRecord, price: float | None, equity: float, position: Any) -> float | None:
        if record.intent is None:
            return None
        if record.intent.weight is not None:
            if price is None or price <= 0:
                return record.intent.quantity
            held = position.quantity * price if position else 0.0
            delta = equity * record.intent.weight - held
            return max(0.0, delta / price) if record.side == "buy" else max(0.0, -delta / price)
        if record.intent.quantity is not None:
            return record.intent.quantity
        if record.side == "sell" and position is not None:
            return position.quantity * record.intent.fraction
        if record.order_type == "stop" and position is not None:
            return min(position.sellable_quantity, record.intent.quantity or position.quantity)
        return 0.0

    def _market_view(self, record: _OrderRecord) -> MarketView:
        asset = record.asset or ""
        row = self._row(asset, self._current_trade_date)
        price = self._phase_price(asset, self._phase)
        return MarketView(
            phase=self._phase,
            trade_date=self._current_trade_date,
            bar_present=row is not None,
            price=price,
            open_price=_number(row.get("open")) if row else None,
            high=_number(row.get("high")) if row else None,
            low=_number(row.get("low")) if row else None,
            volume=_number(row.get("volume")) if row else None,
        )

    def _phase_price(self, asset: str, phase: str) -> float | None:
        row = self._row(asset, self._current_trade_date)
        if row is None:
            return None
        column = "close" if phase == "close" else "open"
        value = _number(row.get(column))
        return value if value is not None and value > 0 else None

    def _refresh_target_parent_for(self, child: _OrderRecord) -> None:
        if child.parent_order_id is not None:
            parent = self._orders.get(child.parent_order_id)
            if parent is not None:
                self._refresh_target_parent(parent)

    def _refresh_target_parent(self, parent: _OrderRecord) -> None:
        if parent.status in {"filled", "canceled", "rejected", "expired"}:
            return
        children = [self._orders[order_id] for order_id in parent.children if order_id in self._orders]
        parent.filled_quantity = sum(child.filled_quantity for child in children)
        open_children = [child for child in children if child.active]
        if open_children:
            status = "partially_filled" if parent.filled_quantity > 0 else "accepted"
            if parent.status != status:
                self._set_order_status(parent, status, "child_active")
            return
        if not children:
            return
        statuses = {child.status for child in children}
        if statuses == {"filled"}:
            target_status, reason = "filled", None
        else:
            priority = ("rejected", "expired", "canceled")
            target_status = next((status for status in priority if status in statuses), "canceled")
            reasons = [f"{child.status}:{child.status_reason}" for child in children if child.status != "filled"]
            reason = "child_outcomes:" + ";".join(reasons)
        if parent.status != target_status or parent.status_reason != reason:
            self._set_order_status(parent, target_status, reason)
    def _check_stops(self, trade_date: str) -> list[FillView]:
        self._drain_phase("intrabar")
        return []

    def _publish_close(self, trade_date: str) -> None:
        prices: dict[tuple[str, str], float] = {}
        highs: dict[tuple[str, str], float] = {}
        positions_by_asset: dict[str, list[str]] = {}
        for book_id, asset in self.account.positions:
            positions_by_asset.setdefault(asset, []).append(book_id)
        self._session_price_phase = "close"
        self._session_market_loaded.clear()
        for asset, book_ids in positions_by_asset.items():
            row = self._row(asset, trade_date)
            price = self._ensure_session_market_price(asset, row=row, row_loaded=True)
            if price is not None and price > 0:
                for book_id in book_ids:
                    prices[(book_id, asset)] = price
            if row is not None:
                high = _number(row.get("high"))
                if high is not None and high > 0:
                    for book_id in book_ids:
                        highs[(book_id, asset)] = high
        self.account.mark(prices, highs)

    def _expire_day_orders(self, index: int, trade_date: str) -> None:
        order_ids = sorted(
            (order_id for order_id in self._active_order_ids
             if self._orders[order_id].tif == "DAY" and self._orders[order_id].eligible_index <= index),
            key=lambda order_id: (self._orders[order_id].order_type == "target", self._orders[order_id].sequence),
        )
        for order_id in order_ids:
            record = self._orders[order_id]
            if record.active:
                self._set_order_status(record, "expired", "day_expired")
                self._refresh_target_parent_for(record)

    def _finalize_pending_orders(self) -> None:
        order_ids = sorted(
            self._active_order_ids,
            key=lambda order_id: (self._orders[order_id].order_type == "target", self._orders[order_id].sequence),
        )
        for order_id in order_ids:
            record = self._orders[order_id]
            if record.active:
                self._set_order_status(record, "expired", "end_of_backtest")
                self._refresh_target_parent_for(record)
    def _submit_terminal_liquidations(self) -> None:
        for (book_id, asset), position in sorted(self.account.positions.items()):
            intent = Order(
                asset, "sell", book_id=book_id, quantity=position.quantity,
                reason="terminal_liquidation", timing="same_close", tif="DAY",
            )
            record = self._create_order_record(
                intent, self._active_batch_id or 0,
                eligible_index=self._current_index, eligible_phase="close",
                allow_odd_lot=True,
            )
            self._terminal_order_ids.add(record.order_id)

    def _expire_terminal_remainders(self) -> None:
        for order_id in sorted(self._terminal_order_ids, key=lambda item: self._orders[item].sequence):
            record = self._orders[order_id]
            if record.active:
                reason = record.status_reason or "remaining_quantity"
                self._set_order_status(record, "expired", f"terminal_unfilled:{reason}")
    def _record_trade(
        self,
        asset: str,
        book_id: str,
        trade_date: str,
        fill: FillView,
        amount: float,
        pnl: float | None,
    ) -> None:
        self._trades.append(
            TradeRecord(
                trade_date=trade_date,
                asset=self.assets[asset],
                book_id=book_id,
                side=fill.side,
                price=round(fill.price, 8),
                quantity=round(fill.quantity, 8),
                amount=round(amount, 8),
                fee=round(fill.fee, 8),
                reason=fill.reason,
                cash_after=round(self.account.cash(book_id), 8),
                position_after=round(fill.position_after, 8),
                pnl=round(pnl, 8) if fill.side == "sell" else None,
            )
        )

    def _mark(self, trade_date: str) -> None:
        equity = self.account.equity()
        rate = equity / self.initial_cash - 1.0 if self.initial_cash else 0.0
        self._equity_points.append(EquityPoint(trade_date, round(equity, 8), round(rate, 10)))
        self._account_snapshots.append(self.account.snapshot(trade_date))
        if self.account.positions:
            self._held_days += 1
    def _order_result_view(self, record: _OrderRecord) -> dict[str, Any]:
        view = record.view()
        def encode_time(value: EventTime) -> dict[str, Any]:
            return {
                "trade_date": value.trade_date,
                "phase": value.phase,
                "sequence": value.sequence,
                "timestamp": value.timestamp.isoformat() if value.timestamp else None,
            }
        return {
            "order_id": view.order_id,
            "parent_order_id": view.parent_order_id,
            "asset": view.asset,
            "book_id": view.book_id,
            "side": view.side,
            "order_type": view.order_type,
            "status": view.status,
            "timing": view.timing,
            "tif": view.tif,
            "requested_quantity": view.requested_quantity,
            "filled_quantity": view.filled_quantity,
            "remaining_quantity": view.remaining_quantity,
            "reason": view.reason,
            "status_reason": view.status_reason,
            "submitted_at": encode_time(view.submitted_at),
            "updated_at": encode_time(view.updated_at),
            "weights": dict(view.weights) if view.weights is not None else None,
        }

    def _build_result(self) -> StrategyResult:
        values = [point.value for point in self._equity_points]
        peak = self.initial_cash if values else 0.0
        curve: list[EquityPoint] = []
        for point in self._equity_points:
            peak = max(peak, point.value)
            drawdown = point.value / peak - 1.0 if peak else 0.0
            curve.append(EquityPoint(point.trade_date, point.value, point.return_rate, round(drawdown, 10)))
        mean_value = sum(values) / len(values) if values else 0.0
        turnover = self._turnover_amount / mean_value if mean_value else 0.0
        metric_values = [self.initial_cash, *values] if values else []
        metric_data = compute_metrics(
            MetricsInput(
                values=metric_values,
                round_trip_returns=self._round_trips,
                exposure=self._held_days / len(values) if values else 0.0,
                turnover=turnover,
            )
        )
        open_positions = []
        for position in self.account.position_views():
            open_positions.append(
                {
                    "asset": position.asset,
                    "book_id": position.book_id,
                    "quantity": round(position.quantity, 8),
                    "last_price": round(position.last_price, 8),
                    "cost_basis": round(position.cost_basis, 8),
                    "unrealized_pnl": round(position.quantity * position.last_price - position.cost_basis, 8),
                }
            )
        policy = serialize_execution_policy(self.policy)
        return StrategyResult(
            strategy_name=str(getattr(self.strategy, "key", "") or self.strategy.__class__.__name__),
            scope=self.scope,
            payload={
                "engine": "single",
                "initial_cash": self.initial_cash,
                "assets": {key: asset.model_dump(mode="json") for key, asset in self.assets.items()},
                "params": dict(self.strategy.params),
                "execution_policy": policy,
                "data_provenance": dict(self.data.provenance),
                "notes": self._notes[-50:],
                "warnings": self._warnings[-50:],
                "screen_calls": self._screen_calls[-50:],
                "account_snapshots": self._account_snapshots,
                "open_positions": open_positions,
                "pending_order_count": len(self._active_order_ids),
                "orders": [self._order_result_view(self._orders[order_id]) for order_id in sorted(self._orders, key=lambda item: self._orders[item].sequence)],
            },
            equity_curve=curve,
            trades=self._trades,
            metrics=PerformanceMetrics(**metric_data),
        )

    def _create_order_record(
        self,
        intent: Order | None,
        callback_batch: int,
        *,
        parent_order_id: str | None = None,
        eligible_index: int | None = None,
        eligible_phase: str | None = None,
        order_type: str | None = None,
        weights: dict[str, float] | None = None,
        book_id: str = "main",
        timing: ExecutionTiming = "next_open",
        tif: TimeInForce = "GTC",
        reason: str | None = None,
        allow_odd_lot: bool = False,
    ) -> _OrderRecord:
        self._order_sequence += 1
        order_id = f"order-{self._order_sequence:06d}"
        if intent is not None and (eligible_index is None or eligible_phase is None):
            eligible_index, eligible_phase = self._eligible_phase(intent.timing, self._phase)
        submitted_at = self._next_event_time()
        resolved_type = order_type or (intent.order_type if intent is not None else "target")
        record = _OrderRecord(
            order_id=order_id,
            parent_order_id=parent_order_id,
            intent=intent,
            asset=intent.asset if intent is not None else None,
            book_id=intent.book_id if intent is not None else book_id,
            side=intent.side if intent is not None else "buy",
            order_type=resolved_type,
            timing=intent.timing if intent is not None else timing,
            tif=intent.tif if intent is not None else tif,
            reason=reason if reason is not None else (intent.reason if intent is not None else "target"),
            requested_quantity=intent.quantity if intent is not None else None,
            remaining_quantity=intent.quantity if intent is not None else None,
            submitted_at=submitted_at,
            updated_at=submitted_at,
            sequence=self._order_sequence,
            eligible_index=self._current_index if eligible_index is None else eligible_index,
            eligible_phase=eligible_phase or "open",
            callback_batch=callback_batch,
            weights=dict(weights) if weights is not None else None,
            allow_odd_lot=allow_odd_lot,
        )
        self._orders[order_id] = record
        self._active_order_ids.add(order_id)
        self._queue_order_event(record)
        return record

    def _eligible_phase(self, timing: ExecutionTiming, submit_phase: str) -> tuple[int, str]:
        if timing == "same_open":
            if submit_phase not in {"start", "open"}:
                raise ValueError("same_open order timing is invalid after the open phase")
            return self._current_index, "open"
        if timing == "same_close":
            if submit_phase not in {"start", "open", "intrabar", "close"}:
                raise ValueError("same_close order timing is invalid in this phase")
            return self._current_index, "close"
        if timing not in {"next_open", "next_close"}:
            raise ValueError(f"unknown execution timing: {timing}")
        eligible_index = self._current_index if submit_phase == "start" else self._current_index + 1
        return eligible_index, "open" if timing == "next_open" else "close"

    def _submit_target_weights(
        self,
        context: StrategyContext,
        weights: Mapping[Any, float],
        *,
        book_id: str = "main",
        reason: str = "target",
        timing: ExecutionTiming = "next_open",
        tif: TimeInForce = "GTC",
    ) -> str:
        self._ensure_decision_context(context)
        self._validate_book(book_id)
        normalized: dict[str, float] = {}
        for asset, weight in weights.items():
            key = self._resolve_asset(asset)
            value = float(weight)
            if not isfinite(value) or not 0 <= value <= 1:
                raise ValueError("target weights must be between 0 and 1")
            normalized[key] = value
        if sum(normalized.values()) > 1.0 + 1e-12:
            raise ValueError("target weights must sum to at most 1")
        eligible_index, eligible_phase = self._eligible_phase(timing, context.phase)
        for order_id in list(self._active_order_ids):
            existing = self._orders[order_id]
            if existing.book_id == book_id and existing.order_type != "stop":
                self._cancel_record(existing, "replaced")
        parent = self._create_order_record(
            None,
            self._active_batch_id or 0,
            eligible_index=eligible_index,
            eligible_phase=eligible_phase,
            order_type="target",
            weights=normalized,
            book_id=book_id,
            timing=timing,
            tif=tif,
            reason=reason,
        )
        return parent.order_id

    def _submit_order(
        self,
        context: StrategyContext,
        *,
        asset: Any,
        side: str,
        weight: float | None = None,
        quantity: float | None = None,
        fraction: float = 1.0,
        book_id: str = "main",
        reason: str = "signal",
        timing: ExecutionTiming = "next_open",
        tif: TimeInForce = "GTC",
    ) -> str:
        self._ensure_decision_context(context)
        self._validate_book(book_id)
        key = self._resolve_asset(asset)
        if side == "buy" and quantity is None and weight is None:
            raise ValueError("buy requires weight or quantity")
        order = Order(
            key, side, book_id=book_id, weight=weight, quantity=quantity,
            fraction=fraction, reason=reason, timing=timing, tif=tif,
        )
        eligible_index, eligible_phase = self._eligible_phase(timing, context.phase)
        callback_batch = self._active_batch_id or 0
        record = self._create_order_record(
            order, callback_batch, eligible_index=eligible_index, eligible_phase=eligible_phase,
        )
        replaced = [
            self._orders[order_id]
            for order_id in list(self._active_order_ids)
            if order_id != record.order_id
            and self._orders[order_id].order_type == "market"
            and self._orders[order_id].asset == key
            and self._orders[order_id].book_id == book_id
            and self._orders[order_id].side == side
            and self._orders[order_id].timing == timing
            and self._orders[order_id].tif == tif
            and self._orders[order_id].callback_batch == callback_batch
        ]
        for old in replaced:
            self._cancel_record(old, "replaced")
        return record.order_id

    def _set_stop(
        self,
        context: StrategyContext,
        asset: Any,
        price: float | None,
        *,
        book_id: str = "main",
        quantity: float | None = None,
        tif: TimeInForce = "GTC",
    ) -> str | None:
        self._ensure_decision_context(context)
        self._validate_book(book_id)
        key = self._resolve_asset(asset)
        active_stops = [
            self._orders[order_id]
            for order_id in list(self._active_order_ids)
            if self._orders[order_id].order_type == "stop"
            and self._orders[order_id].asset == key
            and self._orders[order_id].book_id == book_id
        ]
        if price is None:
            for stop in active_stops:
                self._cancel_record(stop, "stop_cleared")
            return None
        value = float(price)
        if not isfinite(value) or value <= 0:
            raise ValueError("stop price must be positive and finite")
        for stop in active_stops:
            self._cancel_record(stop, "replaced")
        active_for_bar = context.phase in {"start", "open"}
        eligible_index = self._current_index if active_for_bar else self._current_index + 1
        intent = Order(
            key, "sell", book_id=book_id, quantity=quantity, reason="stop",
            timing="same_open" if active_for_bar else "next_open", tif=tif,
            order_type="stop", stop_price=value,
        )
        record = self._create_order_record(
            intent, self._active_batch_id or 0, eligible_index=eligible_index,
            eligible_phase="intrabar", order_type="stop",
        )
        return record.order_id

    def _cancel_record(self, record: _OrderRecord, reason: str) -> None:
        if not record.active:
            return
        self._set_order_status(record, "canceled", reason)
        self._refresh_target_parent_for(record)

    def _cancel_order(self, context: StrategyContext, order_id: str) -> None:
        self._ensure_decision_context(context)
        record = self._orders.get(order_id)
        if record is None:
            raise ValueError(f"unknown order_id: {order_id}")
        if not record.active:
            return
        if record.order_type == "target":
            for child_id in list(record.children):
                child = self._orders.get(child_id)
                if child is not None:
                    self._cancel_record(child, "parent_canceled")
        self._cancel_record(record, "user_canceled")

    def _cancel(self, context: StrategyContext, asset: Any, *, book_id: str = "main") -> None:
        self._ensure_decision_context(context)
        self._validate_book(book_id)
        key = self._resolve_asset(asset)
        for order_id in list(self._active_order_ids):
            record = self._orders[order_id]
            if record.book_id != book_id or record.order_type == "stop":
                continue
            if record.asset == key or (record.order_type == "target" and key in (record.weights or {})):
                self._cancel_order(context, record.order_id)

    def _context_orders(self, *, active_only: bool = True, book_id: str | None = None) -> tuple[OrderView, ...]:
        if book_id is not None:
            self._validate_book(book_id)
        records = self._active_order_ids if active_only else self._orders.keys()
        return tuple(
            self._orders[order_id].view()
            for order_id in sorted(records, key=lambda item: self._orders[item].sequence)
            if book_id is None or self._orders[order_id].book_id == book_id
        )

    def _context_price(self, asset: Any) -> float | None:
        key = self._resolve_asset(asset)
        if self._session_price_phase != "start":
            self._ensure_session_market_price(key)
        return self._session_market_prices.get(key)

    def _ensure_decision_context(self, context: StrategyContext) -> None:
        if self._readonly or context.phase == "finish":
            raise RuntimeError("orders are read-only during finish callbacks")
        if context.phase not in {"start", "open", "intrabar", "close"}:
            raise RuntimeError(f"orders are unavailable during {context.phase} callbacks")

    def _validate_book(self, book_id: str) -> None:
        if book_id not in self._book_ids:
            raise ValueError(f"unknown book: {book_id}")
    def _resolve_asset(self, asset: Any) -> str:
        if isinstance(asset, AssetRef):
            candidate = asset.key
        else:
            text = str(asset).strip()
            candidate = self._lookup.get(text) or self._lookup.get(text.split(":")[-1])
        if candidate not in self.assets:
            raise ValueError(f"asset is outside the declared scope: {asset}")
        return candidate

    def _load_prices(self, keys: list[str]) -> None:
        source = self.data.bar_source
        if source is None:
            return
        missing = [key for key in dict.fromkeys(keys) if key not in self._price_cache]
        for key, source_frame in source.load(missing):
            dates = self.frames[key].dates
            if tuple(source_frame["trade_date"]) != dates:
                raise ValueError(f"price calendar changed for {key}")
            self._price_cache[key] = _Frame(dates, source_frame, tuple(source_frame.columns))
            self.price_loads += 1
            # Include the date strings, potential close index and per-frame overhead.
            size = int(source_frame.memory_usage(index=True).sum()) + len(dates) * 112 + 8192
            self._price_sizes[key] = size
            self._price_bytes += size
            while self._price_bytes > self.price_budget and len(self._price_cache) > 1:
                evicted, _ = self._price_cache.popitem(last=False)
                self._price_bytes -= self._price_sizes.pop(evicted)
                self._close_indexes.pop(evicted, None)

    def _price_frame(self, key: str) -> _Frame | None:
        if self.data.bar_source is None or key not in self.frames:
            return self.frames.get(key)
        if key not in self._price_cache:
            self._load_prices([key])
        self._price_cache.move_to_end(key)
        return self._price_cache[key]

    def _context_histories(self, assets: Any, cutoff: str | None, bars: int | None) -> dict[str, pd.DataFrame]:
        keys = list(dict.fromkeys(self._resolve_asset(asset) for asset in assets))
        result = {}
        for i in range(0, len(keys), 128):
            group = keys[i:i + 128]
            if cutoff is not None:
                self._load_prices(group)
            for key in group:
                result[key] = self._context_history(key, cutoff, bars)
        return result

    def _context_history(
        self,
        asset: Any,
        cutoff: str | None,
        bars: int | None,
        after: str | None = None,
    ) -> pd.DataFrame:
        if self._progress is not None:
            done = len(self.dates) if self._phase == "finish" else self._current_index
            self._progress(
                done,
                len(self.dates),
                f"计算：{self._current_trade_date} 策略历史查询",
            )
        key = self._resolve_asset(asset)
        frame = self._price_frame(key) if cutoff is not None else None
        request = self.requirements.bars
        if frame is None or cutoff is None:
            return pd.DataFrame(columns=("trade_date", *request.fields) if request else _REQUIRED_BAR_COLUMNS)
        end = bisect_right(frame.dates, cutoff)
        start = bisect_right(frame.dates, after) if after is not None else 0
        if bars is not None:
            count = max(0, int(bars))
            start = max(start, end - count) if count else end
        if request:
            return frame.window(start, end, request.fields)
        records = frame.source.iloc[start:end].to_dict(orient="records")
        return pd.DataFrame(records, columns=frame.columns)

    def _context_series(self, name: str, cutoff: str | None, bars: int | None) -> pd.Series:
        series = self.series.get(name)
        if series is None:
            return pd.Series(dtype=float, name=name)
        if cutoff is None:
            result = series.iloc[0:0]
        elif self._series_sorted.get(name, False):
            end = series.index.searchsorted(cutoff, side="right")
            result = series.iloc[:end]
        else:
            result = series.loc[series.index <= cutoff]
        if bars is not None:
            count = max(0, int(bars))
            result = result.iloc[-count:] if count else result.iloc[0:0]
        return result.copy(deep=True)

    def _context_feature_history(
        self, name: str, asset: Any, cutoff: str | None, event: EventTime,
    ) -> pd.DataFrame:
        reader = self.data.datasets.get(name)
        if reader is None:
            raise ValueError(f"no declared dataset named {name!r}")
        key = self._resolve_asset(asset)
        return reader.history(key, cutoff, event)

    def _context_cross_section(
        self, name: str, assets: Any, cutoff: str | None, event: EventTime,
    ) -> pd.DataFrame:
        reader = self.data.datasets.get(name)
        if reader is None:
            raise ValueError(f"no declared dataset named {name!r}")
        keys = list(self.assets) if assets is None else list(dict.fromkeys(self._resolve_asset(a) for a in assets))
        if len(keys) <= 128:
            return reader.cross_section(keys, cutoff, event)
        chunks = []
        for start in range(0, len(keys), 128):
            if self._progress:
                self._progress(self._current_index, len(self.dates), f"计算：{event.trade_date} {name} {start}/{len(keys)}")
            chunks.append(reader.cross_section(keys[start:start + 128], cutoff, event))
        return pd.concat(chunks, ignore_index=True)

    def _context_feature(
        self, name: str, asset: Any | None, cutoff: str | None, event: EventTime | None = None,
    ) -> dict[str, Any] | None:
        if name in self.data.datasets:
            history = self._context_feature_history(name, asset, cutoff, event)
            return None if history.empty else _plain_dict(history.iloc[-1].to_dict())
        index = self._feature_indexes.get(name)
        if cutoff is None:
            return None
        if index is None:
            snapshot = self._feature_snapshots.get(name)
            if snapshot is None:
                return None
            index = _build_feature_index_from_snapshot(snapshot)
            if index is None:
                return None
            self._feature_indexes[name] = index
        rows = index.all_rows
        if asset is not None:
            key = self._resolve_asset(asset)
            if index.asset_column:
                target = key if index.asset_column == "asset" else self.assets[key].code
                rows = index.by_asset.get(str(target))
                if rows is None:
                    return None
        end = bisect_right(rows.sorted_dates, cutoff)
        if end == 0:
            return None
        if rows.first_duplicate_date is not None and rows.first_duplicate_date <= cutoff:
            candidates = index.frame.iloc[list(rows.original_rows)]
            candidates = candidates[candidates["trade_date"] <= cutoff]
            if candidates.empty:
                return None
            record = candidates.sort_values("trade_date").iloc[-1].to_dict()
        else:
            record = index.frame.iloc[rows.sorted_rows[end - 1]].to_dict()
        return _plain_dict(record)

    def _context_selection(
        self,
        name: str,
        cutoff: str | None,
        visible_cutoff: str | None,
    ) -> list[dict[str, Any]]:
        if cutoff is not None and visible_cutoff is None:
            raise ValueError("selection has no visible cutoff")
        if cutoff is not None and cutoff > visible_cutoff:
            raise ValueError(f"selection as_of {cutoff} is after visible cutoff {visible_cutoff}")
        index = self._selection_indexes.get(name)
        if index is None or cutoff is None:
            return []
        positions = index.rows_by_date.get(cutoff)
        if not positions:
            return []
        records = index.frame.iloc[list(positions)].to_dict(orient="records")
        return [_plain_dict(row) for row in records]

    def _context_screen(
        self,
        expression: str,
        cutoff: str | None,
        visible_cutoff: str | None,
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        if cutoff is not None and visible_cutoff is None:
            raise ValueError("screen has no visible cutoff")
        if cutoff is not None and cutoff > visible_cutoff:
            raise ValueError(f"screen as_of {cutoff} is after visible cutoff {visible_cutoff}")
        if cutoff is None:
            raise ValueError("screen requires a visible as_of date")
        screener = self.data.screener
        if screener is None:
            raise RuntimeError("no expression screener is configured for this run")
        result = screener.screen(cutoff, expression, **kwargs)
        rows = getattr(result, "rows", result)
        records = [row.to_dict() if hasattr(row, "to_dict") else dict(row) for row in rows]
        visible: list[dict[str, Any]] = []
        for row in records:
            asset = row.get("asset") or row.get("key") or row.get("code")
            if asset is None:
                visible.append(row)
                continue
            try:
                key = self._resolve_asset(asset)
            except ValueError:
                continue
            visible.append(row) if key in self.assets else None
        self._screen_calls.append({"as_of": cutoff, "expression": expression, "count": len(visible)})
        return visible

    def _begin_market_session(self, trade_date: str) -> None:
        self._release_settled_shares()
        self._session_previous_date = _previous_global_date(self.all_dates, trade_date)
        self._session_price_phase = "open"
        self._session_market_prices = {}
        self._session_market_loaded = set()
        demanded_assets = {asset for _, asset in self.account.positions}
        order_ids = self._active_order_ids | self._pending_order_event_ids
        for order_id in order_ids:
            record = self._orders.get(order_id)
            if record is None:
                continue
            if record.asset is not None:
                demanded_assets.add(record.asset)
            demanded_assets.update(record.weights or ())
        for asset in demanded_assets:
            self._ensure_session_market_price(asset)
        self._apply_session_market_prices()
    def _release_settled_shares(self) -> None:
        for book_id, asset, quantity in self._settlement_queue.pop(self._current_index, []):
            position = self.account.position_record(asset, book_id)
            if position is not None:
                position.sellable_quantity = min(position.quantity, position.sellable_quantity + quantity)

    def _apply_session_market_prices(self, asset: str | None = None) -> None:
        if asset is not None:
            price = self._session_market_prices.get(asset)
            if price is not None:
                for book_id in self._book_ids:
                    position = self.account.position_record(asset, book_id)
                    if position is not None:
                        position.last_price = price
            return
        for (_, held_asset), position in self.account.positions.items():
            price = self._session_market_prices.get(held_asset)
            if price is not None:
                position.last_price = price

    def _set_session_market_price(self, asset: str, price: float) -> None:
        self._session_market_prices[asset] = price
        self._session_market_loaded.add(asset)
        self._apply_session_market_prices(asset)

    def _execution_open(self, asset: str, trade_date: str) -> float | None:
        row = self._row(asset, trade_date)
        price = _number(row.get("open")) if row else None
        return price if price is not None and price > 0 else None

    def _ensure_session_market_price(
        self,
        asset: str,
        *,
        row: dict[str, Any] | None = None,
        row_loaded: bool = False,
    ) -> float | None:
        if asset in self._session_market_loaded:
            return self._session_market_prices.get(asset)
        self._session_market_loaded.add(asset)
        trade_date = self._current_trade_date
        if self._session_price_phase == "open":
            price = self._execution_open(asset, trade_date)
            if price is None:
                price = self._last_close(asset, self._session_previous_date)
            if price > 0:
                self._session_market_prices[asset] = price
            return self._session_market_prices.get(asset)
        if self._session_price_phase == "close":
            if not row_loaded:
                row = self._row(asset, trade_date)
            close = _number(row.get("close")) if row else None
            if close is not None and close > 0:
                self._session_market_prices[asset] = close
            else:
                prior = self._last_close(asset, self._session_previous_date)
                if prior > 0:
                    self._session_market_prices[asset] = prior
                elif asset not in self._session_market_prices:
                    opening = self._execution_open(asset, trade_date)
                    if opening is not None:
                        self._session_market_prices[asset] = opening
            return self._session_market_prices.get(asset)
        return self._session_market_prices.get(asset)

    def _last_close(self, asset: str, cutoff: str | None) -> float:
        if cutoff is None:
            return 0.0
        frame = self._price_frame(asset)
        if frame is None:
            return 0.0
        index = self._close_indexes.setdefault(asset, _CloseIndex())
        end = bisect_right(frame.dates, cutoff)
        if end > index.processed:
            close_values = frame.source["close"]
            for position in range(index.processed, end):
                value = _number(close_values.iloc[position])
                if value is not None and value > 0:
                    index.dates.append(frame.dates[position])
                    index.prices.append(value)
            index.processed = end
        valid_position = bisect_right(index.dates, cutoff) - 1
        return index.prices[valid_position] if valid_position >= 0 else 0.0

    def _fee_rate(self, side: str, trade_date: str) -> float:
        if self.policy.fee_schedule:
            rate: float | None = None
            for effective, buy_bps, sell_bps in self.policy.fee_schedule:
                if effective > trade_date:
                    break
                rate = buy_bps if side == "buy" else sell_bps
            if rate is not None:
                return rate
        return self.cost.commission_bps if side == "buy" else self.cost.commission_bps + self.cost.stamp_duty_bps

    def _fee(self, side: str, amount: float, trade_date: str) -> float:
        return self.cost.fee_at_bps(amount, self._fee_rate(side, trade_date))

    def _block_reason(self, asset: str, trade_date: str) -> str | None:
        row = self._row(asset, trade_date)
        if row is None:
            return "missing"
        volume = _number(row.get("volume"))
        if volume is not None and volume <= 0:
            return "suspended"

        return None

    def _clear_stop_if_flat(self, book_id: str, asset: str, *, skip_order_id: str | None = None) -> None:
        if self.account.position_record(asset, book_id) is None:
            self._stops.pop((book_id, asset), None)
            for order_id in list(self._active_order_ids):
                record = self._orders[order_id]
                if order_id != skip_order_id and record.order_type == "stop" and record.book_id == book_id and record.asset == asset:
                    self._cancel_record(record, "position_closed")

    def _log(self, message: str) -> None:
        self._notes.append(message)

    def _warn(self, trade_date: str, message: str) -> None:
        self._warnings.append(f"{trade_date} {message}")

    def _row(self, asset: str, trade_date: str) -> dict[str, Any] | None:
        frame = self._price_frame(asset)
        return frame.row(trade_date) if frame else None


def _prepare_frame(frame: pd.DataFrame, asset: str) -> _Frame:
    missing = set(_REQUIRED_BAR_COLUMNS) - set(frame.columns)
    if missing:
        raise ValueError(f"daily bars for {asset} missing columns: {', '.join(sorted(missing))}")
    data = frame.copy(deep=True)
    data["trade_date"] = data["trade_date"].map(_date_text)
    duplicates = data["trade_date"].duplicated(keep=False)
    if duplicates.any():
        duplicate_date = str(data.loc[duplicates, "trade_date"].iloc[0])
        raise ValueError(f"duplicate daily bar key for {asset}: {duplicate_date}")
    data = data.sort_values("trade_date").reset_index(drop=True)
    dates = tuple(data["trade_date"].tolist())
    return _Frame(dates, data, tuple(data.columns))

def _trim_warmup(frame: _Frame, first_execution_date: str, warmup_bars: int) -> _Frame:
    execution_start = bisect_left(frame.dates, first_execution_date)
    keep_start = max(0, execution_start - warmup_bars) if warmup_bars else execution_start
    dates = frame.dates[keep_start:]
    if dates == frame.dates:
        return frame
    source = frame.source.iloc[keep_start:].reset_index(drop=True)
    return _Frame(dates, source, frame.columns)


def _trim_series(series: pd.Series, first_execution_date: str, warmup_bars: int) -> pd.Series:
    result = series.copy(deep=True)
    dates = [_date_text(value) for value in result.index]
    before = [index for index, date in enumerate(dates) if date < first_execution_date]
    after = [index for index, date in enumerate(dates) if date >= first_execution_date]
    keep = before[-warmup_bars:] if warmup_bars else []
    indices = keep + after
    trimmed = result.iloc[indices].copy(deep=True)
    trimmed.index = [dates[index] for index in indices]
    return trimmed


def _build_row_group(positions: tuple[int, ...] | range, dates: list[str]) -> _RowGroup:
    sorted_rows = tuple(sorted(positions, key=dates.__getitem__))
    sorted_dates = tuple(dates[position] for position in sorted_rows)
    first_duplicate = next(
        (date for previous, date in zip(sorted_dates, sorted_dates[1:]) if date == previous),
        None,
    )
    return _RowGroup(positions, sorted_dates, sorted_rows, first_duplicate)


def _prepare_feature_snapshot(source: Any) -> pd.DataFrame | None:
    if not isinstance(source, pd.DataFrame) or source.empty or "trade_date" not in source.columns:
        return None
    frame = source.copy(deep=True)
    frame["trade_date"] = frame["trade_date"].map(_date_text)
    return frame


def _build_feature_index_from_snapshot(frame: pd.DataFrame) -> _FeatureIndex | None:
    dates = frame["trade_date"].tolist()
    positions = range(len(frame))
    column = "asset" if "asset" in frame.columns else "code" if "code" in frame.columns else None
    by_asset: dict[str, _RowGroup] = {}
    if column is not None:
        grouped: dict[str, list[int]] = {}
        for position, key in enumerate(frame[column].astype(str).tolist()):
            grouped.setdefault(key, []).append(position)
        by_asset = {
            key: _build_row_group(tuple(rows), dates) for key, rows in grouped.items()
        }
    return _FeatureIndex(
        frame=frame,
        asset_column=column,
        all_rows=_build_row_group(positions, dates),
        by_asset=by_asset,
    )


def _build_selection_index(source: Any) -> _SelectionIndex | None:
    if not isinstance(source, pd.DataFrame) or source.empty or "trade_date" not in source.columns:
        return None
    frame = source.copy(deep=True)
    frame["trade_date"] = frame["trade_date"].map(_date_text)
    grouped: dict[str, list[int]] = {}
    for position, date in enumerate(frame["trade_date"].tolist()):
        grouped.setdefault(date, []).append(position)
    return _SelectionIndex(
        frame=frame,
        rows_by_date={date: tuple(rows) for date, rows in grouped.items()},
    )

def _has_rows(frame: Any) -> bool:
    return isinstance(frame, pd.DataFrame) and not frame.empty


def _date_text(value: Any) -> str:
    return normalize_daily_date(value)

def _number(value: Any) -> float | None:
    if value is None or pd.isna(value):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if isfinite(result) else None


def _in_scope(date: str, scope: MarketScope) -> bool:
    return (scope.start_date is None or date >= scope.start_date) and (scope.end_date is None or date <= scope.end_date)


def _previous_global_date(dates: list[str], date: str) -> str | None:
    position = bisect_left(dates, date) - 1
    return dates[position] if position >= 0 else None


def _plain_dict(row: Mapping[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in row.items():
        if pd.isna(value):
            result[key] = None
        elif hasattr(value, "item"):
            result[key] = value.item()
        else:
            result[key] = value
    return result


__all__ = ["BacktestEngine", "DEFAULT_INITIAL_CASH"]
