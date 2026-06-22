import pandas as pd
from fastapi.testclient import TestClient

from app.core.config import PathSettings, Settings
from app.data.storage.parquet_store import MarketDataStore
from app.main import app, create_app


def test_health_check() -> None:
    response = TestClient(app).get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "app": "quant-backtest-web",
        "env": "development",
    }


def test_data_status_reports_local_dataset_presence(tmp_path) -> None:
    store = MarketDataStore(tmp_path)
    store.write_stock_basic(data=pd.DataFrame([{"ts_code": "000001.SZ"}]))

    test_app = create_app(Settings(paths=PathSettings(data_dir=tmp_path)))
    response = TestClient(test_app).get("/data/status")

    assert response.status_code == 200
    assert response.json() == {
        "data_dir": tmp_path.as_posix(),
        "stock_basic": True,
        "trade_calendar_sse": False,
    }
