from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes.backtests import router as backtests_router
from app.api.routes.chart import router as chart_router
from app.api.routes.data import router as data_router
from app.api.routes.portfolio_backtest import router as portfolio_backtest_router
from app.api.routes.portfolio_strategies import router as portfolio_strategies_router
from app.api.routes.screener import factors_router, router as screener_router
from app.api.routes.strategy import router as strategy_router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging


STATIC_DIR = Path(__file__).resolve().parent / "web" / "static"


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create the FastAPI application."""
    active_settings = settings or get_settings()
    configure_logging(active_settings)

    app = FastAPI(title=active_settings.app.name)
    app.state.settings = active_settings
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(backtests_router)
    app.include_router(chart_router)
    app.include_router(data_router)
    app.include_router(portfolio_backtest_router)
    app.include_router(portfolio_strategies_router)
    app.include_router(factors_router)
    app.include_router(screener_router)
    app.include_router(strategy_router)

    @app.get("/app", include_in_schema=False)
    def frontend_app() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/health", tags=["system"])
    def health_check() -> dict[str, str]:
        return {
            "status": "ok",
            "app": active_settings.app.name,
            "env": active_settings.app.env,
        }

    return app


app = create_app()
