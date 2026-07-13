from __future__ import annotations

import pandas as pd
import pytest

from app.data.calendar import TradingCalendarService
from app.data.storage.parquet_store import MarketDataStore


def test_trading_calendar_service_queries_trade_dates(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    _write_calendar(store)
    service = TradingCalendarService(store)

    assert service.is_trade_date("20260102") is True
    assert service.is_trade_date("20260103") is False
    assert service.previous_trade_date("20260106") == "20260105"
    assert service.trade_dates("20260101", "20260106") == ["20260102", "20260105", "20260106"]
    assert service.lookback_trade_date("20260106", 2) == "20260102"
    assert service.latest_trade_date(on_or_before="20260104") == "20260102"
    assert service.count_trade_days("20260101", "20260106") == 3


def test_trading_calendar_service_reuses_instance_cache(tmp_path, monkeypatch) -> None:
    store = MarketDataStore(tmp_path)
    _write_calendar(store)
    service = TradingCalendarService(store)
    calls = 0
    original = pd.read_parquet

    def read_parquet_once(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(pd, "read_parquet", read_parquet_once)

    assert service.is_trade_date("20260102") is True
    assert service.is_trade_date("20260105") is True
    assert calls == 1


def test_trading_calendar_service_rejects_missing_calendar(tmp_path) -> None:
    service = TradingCalendarService(MarketDataStore(tmp_path))

    with pytest.raises(ValueError, match="trade calendar is missing"):
        service.trade_dates("20260101", "20260106")


def _write_calendar(store: MarketDataStore) -> None:
    store.write_trade_calendar(
        pd.DataFrame(
            [
                {"exchange": "SSE", "cal_date": "20260101", "is_open": 0, "pretrade_date": "20251231"},
                {"exchange": "SSE", "cal_date": "20260102", "is_open": 1, "pretrade_date": "20251231"},
                {"exchange": "SSE", "cal_date": "20260103", "is_open": 0, "pretrade_date": "20260102"},
                {"exchange": "SSE", "cal_date": "20260104", "is_open": 0, "pretrade_date": "20260102"},
                {"exchange": "SSE", "cal_date": "20260105", "is_open": 1, "pretrade_date": "20260102"},
                {"exchange": "SSE", "cal_date": "20260106", "is_open": 1, "pretrade_date": "20260105"},
            ]
        )
    )
