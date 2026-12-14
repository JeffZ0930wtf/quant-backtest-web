import pandas as pd
from fastapi.testclient import TestClient

from app.core.config import PathSettings, Settings
from app.data.storage.parquet_store import MarketDataStore
from app.main import app, create_app


def test_health_check() -> None:
    response = TestClient(app).get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["app"] == "quant-backtest-web"
    assert body["env"] == "development"
    # 定时任务状态是运维可见字段，不参与全等比较，但必须存在。
    assert "scheduler" in body
    assert isinstance(body["scheduler"], dict)


def test_data_status_reports_local_dataset_presence(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_stock_basic(data=pd.DataFrame([{"ts_code": "000001.SZ"}]))
    store.write_daily_bars(_bars("000001.SZ"), asset_type="stock", code="000001.SZ")
    store.write_daily_basic(
        pd.DataFrame([{"ts_code": "000001.SZ", "trade_date": "20260102", "total_mv": 100.0}]),
        code="000001.SZ",
    )

    test_app = create_app(Settings(paths=PathSettings(data_dir=tmp_path)))
    response = TestClient(test_app).get("/data/status", params={"trade_date": "20260102"})

    assert response.status_code == 200
    assert response.json() == {
        "data_dir": tmp_path.as_posix(),
        "stock_basic": True,
        "trade_calendar_sse": False,
        "stock_basic_count": 1,
        "expected_count": 1,
        "daily_file_count": 1,
        "daily_basic_file_count": 1,
        "daily_range_ready_count": None,
        "daily_basic_range_ready_count": None,
        "daily_exact_date_ready_count": 1,
        "daily_basic_exact_date_ready_count": 1,
        "daily_ready_ratio": 1.0,
        "daily_basic_ready_ratio": 1.0,
        "daily_health": "good",
        "daily_basic_health": "good",
        "start_date": None,
        "end_date": None,
        "trade_date": "20260102",
        "warnings": [],
        "datasets": {
            "daily": {"exists": True, "status": "ready", "latest_date": "20260105", "files": 1},
            "daily_basic": {"exists": True, "status": "ready", "latest_date": "20260102", "files": 1},
            "amv": {"exists": False, "status": "missing", "latest_date": None},
            "b1_panel": {"exists": False, "status": "missing", "latest_date": None},
            "financials": {
                "exists": False,
                "status": "missing",
                "latest_date": None,
                "latest_period": None,
                "date_basis": "",
                "files": 0,
                "error": None,
            },
        },
    }


def test_history_endpoint_returns_local_bars(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(
        pd.DataFrame(
            [
                {
                    "ts_code": "000001.SZ",
                    "trade_date": "20260102",
                    "open": 10.0,
                    "high": 11.0,
                    "low": 9.8,
                    "close": 10.5,
                    "vol": 1000.0,
                    "amount": 10500.0,
                }
            ]
        ),
        asset_type="stock",
        code="000001.SZ",
    )

    test_app = create_app(Settings(paths=PathSettings(data_dir=tmp_path)))
    response = TestClient(test_app).get(
        "/data/history/stock/000001.SZ",
        params={"start_date": "20260101", "end_date": "20260131"},
    )

    assert response.status_code == 200
    assert response.json() == [
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260102",
            "open": 10.0,
            "high": 11.0,
            "low": 9.8,
            "close": 10.5,
            "vol": 1000.0,
            "amount": 10500.0,
        }
    ]


def test_history_query_endpoint_returns_multiple_assets(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(_bars("000001.SZ"), asset_type="stock", code="000001.SZ")
    store.write_daily_bars(_bars("000001.SH"), asset_type="index", code="000001.SH")

    test_app = create_app(Settings(paths=PathSettings(data_dir=tmp_path)))
    response = TestClient(test_app).post(
        "/data/history/query",
        json={
            "assets": [
                {"asset_type": "stock", "code": "000001.SZ"},
                {"asset_type": "index", "code": "000001.SH"},
            ],
            "start_date": "20260103",
            "end_date": "20260131",
            "frequency": "daily",
            "adjust": "none",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"stock:000001.SZ", "index:000001.SH"}
    for key in body:
        assert len(body[key]) == 1
        row = body[key][0]
        assert row["trade_date"] == "20260105"
        assert row["close"] == 10.2
        # 历史查询现在统一附带 raw_close（未复权价），方便前端与复权价对照
        assert row["raw_close"] == 10.2


def test_availability_endpoint_reports_local_coverage(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_daily_bars(_bars("000001.SZ"), asset_type="stock", code="000001.SZ")

    test_app = create_app(Settings(paths=PathSettings(data_dir=tmp_path)))
    response = TestClient(test_app).post(
        "/data/availability",
        json={
            "assets": [{"asset_type": "stock", "code": "000001.SZ"}],
            "start_date": "20260101",
            "end_date": "20260131",
            "frequency": "daily",
            "adjust": "none",
        },
    )

    assert response.status_code == 200
    assert response.json()["stock:000001.SZ"] == {
        "asset": {"asset_type": "stock", "code": "000001.SZ"},
        "exists": True,
        "rows": 2,
        "start_date": "20260102",
        "end_date": "20260105",
        "requested_start_date": "20260101",
        "requested_end_date": "20260131",
        "covers_requested_range": False,
    }

def _bars(code: str) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"ts_code": code, "trade_date": "20260102", "close": 10.5},
            {"ts_code": code, "trade_date": "20260105", "close": 10.2},
        ]
    )

