from __future__ import annotations

import pandas as pd
import pytest

from app.backtest import adapters
from app.backtest.data import EngineData
from app.backtest.engine import BacktestEngine
from app.backtest.strategy import DecisionStrategy
from app.market.scope import AssetRef, MarketScope


ASSET = "etf:510300.SH"


def _policy():
    from app.backtest.costs import TradeCost
    from app.backtest.orders import ExecutionPolicy

    return ExecutionPolicy(cost=TradeCost(
        commission_bps=0,
        fixed_fee=0,
        min_commission=0,
        stamp_duty_bps=0,
        lot_size=1,
        allow_fractional=True,
    ))


def test_adapter_context_reports_progress_only_when_configured() -> None:
    from app.backtest.adapters import AdapterContext

    events: list[tuple[int, int | None, str]] = []
    context = AdapterContext(
        settings=object(),
        persist=False,
        command_entry="unified",
        effective_entry="unified",
        request_snapshot={},
        _open_backtest=lambda *_args, **_kwargs: None,
        _progress=lambda done, total, message: events.append((done, total, message)),
    )

    context.report_progress(0, None, "准备：读取行情")
    assert events == [(0, None, "准备：读取行情")]

    context._progress = None
    context.report_progress(1, 2, "计算：20260102")
    assert events == [(0, None, "准备：读取行情")]


def test_adapter_prepare_engine_data_forwards_optional_progress(monkeypatch) -> None:
    from app.core.config import PathSettings, Settings
    from app.market import strategy_inputs
    from app.backtest.data import DataRequirements

    scope = MarketScope(assets=[AssetRef.parse(ASSET)], start_date="20260102", end_date="20260102")
    settings = Settings(paths=PathSettings(data_dir="unused"))
    expected = EngineData(bars={}, series={}, features={}, selections={}, provenance={})
    captured: dict[str, object] = {}

    def prepare(_requirements, _scope, _settings, *, progress=None):
        captured["progress"] = progress
        return expected

    monkeypatch.setattr(strategy_inputs, "prepare_engine_data", prepare)
    progress = lambda done, total, message: None

    result = adapters.prepare_engine_data(DataRequirements(), scope, settings, progress=progress)

    assert result is expected
    assert captured["progress"] is progress


def test_engine_reports_each_completed_trading_date() -> None:
    class Noop(DecisionStrategy):
        key = "progress-noop"
        label = "Progress noop"
        default_params = {}

    dates = ["20260102", "20260105", "20260106"]
    prices = [10.0, 10.5, 11.0]
    bars = pd.DataFrame(
        [
            {
                "trade_date": date,
                "open": price,
                "high": price,
                "low": price,
                "close": price,
                "volume": 1000.0,
            }
            for date, price in zip(dates, prices)
        ]
    )
    data = EngineData(bars={ASSET: bars}, series={}, features={}, selections={}, provenance={})
    scope = MarketScope(assets=[AssetRef.parse(ASSET)], start_date=dates[0], end_date=dates[-1])
    events: list[tuple[int, int | None, str]] = []

    BacktestEngine().run(
        Noop(),
        data,
        scope,
        execution_policy=_policy(),
        progress=lambda done, total, message: events.append((done, total, message)),
    )

    assert any(done == 0 and total is None and message.startswith("准备：") for done, total, message in events)
    assert [(done, total, message) for done, total, message in events if message in {f"计算：{day}" for day in dates}] == [
        (1, 3, "计算：20260102"),
        (2, 3, "计算：20260105"),
        (3, 3, "计算：20260106"),
    ]
    for day in dates:
        assert any(message == f"计算：{day} 策略回调开始" for _, _, message in events)
        assert any(message == f"计算：{day} 策略回调完成" for _, _, message in events)


def test_engine_propagates_progress_cancellation_before_strategy_callback() -> None:
    class Noop(DecisionStrategy):
        key = "progress-cancel-noop"
        label = "Progress cancel noop"
        default_params = {}

        def __init__(self) -> None:
            super().__init__()
            self.started = False

        def on_start(self, context) -> None:
            self.started = True

    strategy = Noop()
    bars = pd.DataFrame(
        [{"trade_date": "20260102", "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0}]
    )
    data = EngineData(bars={ASSET: bars}, series={}, features={}, selections={}, provenance={})
    scope = MarketScope(assets=[AssetRef.parse(ASSET)], start_date="20260102", end_date="20260102")

    class Cancelled(Exception):
        pass

    def progress(_done: int, _total: int | None, message: str) -> None:
        if message == "计算：20260102 策略回调开始":
            raise Cancelled()

    with pytest.raises(Cancelled):
        BacktestEngine().run(strategy, data, scope, execution_policy=_policy(), progress=progress)
    assert not strategy.started


def test_engine_propagates_progress_cancellation_inside_history_request() -> None:
    class HistoryReader(DecisionStrategy):
        key = "progress-history-cancel"
        label = "Progress history cancel"
        default_params = {}

        def __init__(self) -> None:
            super().__init__()
            self.entered_close = False

        def on_close(self, context) -> None:
            self.entered_close = True
            context.history(ASSET)

    strategy = HistoryReader()
    bars = pd.DataFrame(
        [{"trade_date": "20260102", "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0}]
    )
    data = EngineData(bars={ASSET: bars}, series={}, features={}, selections={}, provenance={})
    scope = MarketScope(assets=[AssetRef.parse(ASSET)], start_date="20260102", end_date="20260102")

    class Cancelled(Exception):
        pass

    def progress(_done: int, _total: int | None, message: str) -> None:
        if message == "计算：20260102 策略历史查询":
            raise Cancelled()

    with pytest.raises(Cancelled):
        BacktestEngine().run(strategy, data, scope, execution_policy=_policy(), progress=progress)
    assert strategy.entered_close
