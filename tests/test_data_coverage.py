from __future__ import annotations

import pandas as pd

from app.data.coverage import DataCoverageService
from app.data.storage.parquet_store import MarketDataStore


def test_stock_coverage_reports_lightweight_file_counts(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_stock_basic(pd.DataFrame([{"ts_code": "000001.SZ"}, {"ts_code": "600000.SH"}]))
    store.write_trade_calendar(pd.DataFrame([{"cal_date": "20260102", "is_open": 1}]), exchange="SSE")
    store.write_daily_bars(_bars("000001.SZ", "20260102", "20260105"), asset_type="stock", code="000001.SZ")
    store.write_daily_basic(_daily_basic("000001.SZ", "20260102"), code="000001.SZ")

    coverage = DataCoverageService(store).stock_coverage()

    assert coverage.model_dump(mode="json") == {
        "stock_basic_exists": True,
        "trade_calendar_exists": True,
        "stock_basic_count": 2,
        "expected_count": 2,
        "daily_file_count": 1,
        "daily_basic_file_count": 1,
        "daily_range_ready_count": None,
        "daily_basic_range_ready_count": None,
        "daily_exact_date_ready_count": None,
        "daily_basic_exact_date_ready_count": None,
        "daily_ready_ratio": 0.5,
        "daily_basic_ready_ratio": 0.5,
        "daily_health": "bad",
        "daily_basic_health": "bad",
        "start_date": None,
        "end_date": None,
        "trade_date": None,
        "warnings": [],
    }


def test_stock_coverage_checks_requested_date_range(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(_bars("000001.SZ", "20260102", "20260131"), asset_type="stock", code="000001.SZ")
    store.write_daily_bars(_bars("600000.SH", "20260105", "20260131"), asset_type="stock", code="600000.SH")
    store.write_daily_basic(_daily_basic("000001.SZ", "20260102", "20260131"), code="000001.SZ")
    store.write_daily_basic(_daily_basic("600000.SH", "20260105", "20260131"), code="600000.SH")

    coverage = DataCoverageService(store).stock_coverage(start_date="20260102", end_date="20260131")

    assert coverage.daily_range_ready_count == 1
    assert coverage.daily_basic_range_ready_count == 1
    assert coverage.start_date == "20260102"
    assert coverage.end_date == "20260131"


def test_stock_coverage_checks_exact_trade_date(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(_bars("000001.SZ", "20260102", "20260131"), asset_type="stock", code="000001.SZ")
    store.write_daily_bars(_bars("600000.SH", "20260105", "20260131"), asset_type="stock", code="600000.SH")
    store.write_daily_basic(_daily_basic("000001.SZ", "20260102", "20260131"), code="000001.SZ")
    store.write_daily_basic(_daily_basic("600000.SH", "20260105", "20260131"), code="600000.SH")

    coverage = DataCoverageService(store).stock_coverage(trade_date="20260102")

    assert coverage.daily_exact_date_ready_count == 1
    assert coverage.daily_basic_exact_date_ready_count == 1
    assert coverage.trade_date == "20260102"


def test_stock_coverage_reports_ready_ratio_and_health(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_stock_basic(pd.DataFrame([{"ts_code": "000001.SZ"}, {"ts_code": "600000.SH"}]))
    store.write_daily_bars(_bars("000001.SZ", "20260102", "20260105"), asset_type="stock", code="000001.SZ")

    coverage = DataCoverageService(store).stock_coverage(trade_date="20260102")

    assert coverage.daily_file_count == 1
    assert coverage.daily_exact_date_ready_count == 1
    assert coverage.daily_ready_ratio == 0.5
    assert coverage.daily_health == "bad"
    assert coverage.daily_basic_ready_ratio == 0.0
    assert coverage.daily_basic_health == "missing"


def _bars(code: str, start_date: str, end_date: str) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"ts_code": code, "trade_date": start_date, "close": 10.5},
            {"ts_code": code, "trade_date": end_date, "close": 10.2},
        ]
    )


def _daily_basic(code: str, *trade_dates: str) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"ts_code": code, "trade_date": trade_date, "total_mv": 100.0}
            for trade_date in trade_dates
        ]
    )


def test_health_denominator_uses_listing_window(tmp_path) -> None:
    """2024 年上市的新股不该被算成「2014 年以来没数据」。"""
    import pandas as pd

    from app.data.coverage import DataCoverageService
    from app.data.storage.parquet_store import MarketDataStore

    store = MarketDataStore(tmp_path)
    universe = pd.DataFrame(
        [
            {"ts_code": "000001.SZ", "list_date": "19910403", "delist_date": None},
            {"ts_code": "300750.SZ", "list_date": "20180611", "delist_date": None},
            {"ts_code": "920305.BJ", "list_date": "20200101", "delist_date": "20260630"},
        ]
    )
    (tmp_path / "universe").mkdir()
    universe.to_parquet(tmp_path / "universe" / "stock_basic.parquet", index=False)
    store.write_daily_bars(_bars("000001.SZ", "20140101", "20261201"), asset_type="stock", code="000001.SZ")
    store.write_daily_bars(_bars("300750.SZ", "20180611", "20261201"), asset_type="stock", code="300750.SZ")

    service = DataCoverageService(store)
    wide = service.stock_coverage(start_date="20140101", end_date="20261201")
    assert wide.expected_count == 3
    assert wide.daily_range_ready_count == 2  # 920305.BJ 区间内存在但没数据

    after_delist = service.stock_coverage(trade_date="20261201")
    assert after_delist.expected_count == 2  # 920305.BJ 已退市，不进分母
    assert after_delist.daily_exact_date_ready_count == 2
    assert after_delist.daily_health == "good"