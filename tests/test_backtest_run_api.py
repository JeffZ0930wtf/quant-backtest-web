from fastapi.testclient import TestClient

from app.core.config import PathSettings, Settings
from app.main import create_app


def test_backtest_detail_returns_404_for_missing_id(tmp_path) -> None:
    app = create_app(Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results")))

    response = TestClient(app).get("/backtests/missing-id")

    assert response.status_code == 404
    assert response.json() == {"detail": "Backtest run not found: missing-id"}