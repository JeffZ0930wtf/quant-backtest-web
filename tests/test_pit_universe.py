"""PIT 时点股票池的单元测试（纯合成数据，不依赖网络）。"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from fastapi.testclient import TestClient

from app.core.config import PathSettings, Settings
from app.main import create_app
from app.universe.pit import PitUniverse, normalize_date


def _basic() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"ts_code": "000001.SZ", "name": "平安银行", "list_date": "19910403", "delist_date": None},
            {"ts_code": "000002.SZ", "name": "万科A", "list_date": "19910129", "delist_date": "20200110"},
            {"ts_code": "000003.SZ", "name": "未来股", "list_date": "20250101", "delist_date": None},
            {"ts_code": "000004.SZ", "name": "退市股", "list_date": "19910101", "delist_date": "20150601"},
        ]
    )


def _namechange() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "ts_code": "000001.SZ",
                "name": "*ST平安",
                "start_date": "20180401",
                "end_date": "20190101",
            },
            {
                "ts_code": "000001.SZ",
                "name": "平安银行",
                "start_date": "20190102",
                "end_date": None,
            },
        ]
    )


def _suspend() -> pd.DataFrame:
    return pd.DataFrame([{"ts_code": "000002.SZ", "trade_date": "20190603"}])


def _universe() -> PitUniverse:
    return PitUniverse(basic=_basic(), namechange=_namechange(), suspend=_suspend())


def test_normalize_date() -> None:
    assert normalize_date("2020-03-02") == "20200302"
    assert normalize_date("20200302") == "20200302"
    assert normalize_date(pd.Timestamp("2020-03-02")) == "20200302"
    assert normalize_date("") == ""


def test_listing_window() -> None:
    universe = _universe()
    codes = universe.codes_as_of("20190603").codes
    assert "000001.SZ" in codes
    # 2020-01-10 退市，之前还在
    assert "000002.SZ" in universe.codes_as_of("20200109").codes
    assert "000002.SZ" not in universe.codes_as_of("20200110").codes
    # 未来上市的票不能出现在历史里
    assert "000003.SZ" not in universe.codes_as_of("20240101").codes
    assert "000003.SZ" in universe.codes_as_of("20250601").codes
    # 已退市的票不能出现在之后
    assert "000004.SZ" not in universe.codes_as_of("20150601").codes
    assert "000004.SZ" in universe.codes_as_of("20150601".replace("20150601", "20150529")).codes


def test_st_filter_and_toggle() -> None:
    universe = _universe()
    with_st = universe.codes_as_of("20180601", exclude_st=False).codes
    without_st = universe.codes_as_of("20180601", exclude_st=True)
    assert "000001.SZ" in with_st
    assert "000001.SZ" not in without_st.codes
    assert without_st.excluded_st == 1
    # 摘帽之后又能出现
    assert "000001.SZ" in universe.codes_as_of("20200102").codes


def test_suspend_filter() -> None:
    universe = _universe()
    day = universe.codes_as_of("20190603")
    assert "000002.SZ" not in day.codes
    assert day.excluded_suspended == 1
    kept = universe.codes_as_of("20190603", exclude_suspended=False)
    assert "000002.SZ" in kept.codes


def test_missing_basic_degrades_with_warning() -> None:
    universe = PitUniverse(basic=None)
    snapshot = universe.codes_as_of("20200101")
    assert snapshot.codes == []
    assert snapshot.warnings


def test_api_endpoint(monkeypatch, tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    universe_dir = data_dir / "universe"
    universe_dir.mkdir(parents=True)
    _basic().to_parquet(universe_dir / "stock_basic.parquet", index=False)
    _namechange().to_parquet(universe_dir / "namechange.parquet", index=False)
    _suspend().to_parquet(universe_dir / "suspend_d.parquet", index=False)

    settings = Settings()
    settings.paths = PathSettings(
        data_dir=data_dir,
        result_dir=tmp_path / "results",
        log_dir=tmp_path / "logs",
        duckdb_meta_path=tmp_path / "meta.duckdb",
    )
    settings.scheduler.enabled = False
    client = TestClient(create_app(settings))

    response = client.get("/universe/as-of", params={"date": "2019-06-03"})
    assert response.status_code == 200
    body = response.json()
    assert body["trade_date"] == "20190603"
    assert "000001.SZ" in body["codes"]
    assert "000002.SZ" not in body["codes"]  # 当天停牌

    status = client.get("/universe/status").json()
    assert status["ready"] is True
    assert status["stock_basic_rows"] == 4

    bad = client.get("/universe/as-of", params={"date": "2019"})
    assert bad.status_code == 400
