from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes.amv import router as amv_router
from app.api.routes.assets import router as assets_router
from app.api.routes.backtest import router as backtest_router
from app.api.routes.backtests import router as backtests_router
from app.api.routes.chart import router as chart_router
from app.api.routes.data import router as data_router
from app.api.routes.portfolio_backtest import router as portfolio_backtest_router
from app.api.routes.portfolio_strategies import router as portfolio_strategies_router
from app.api.routes.screener import factors_router, router as screener_router
from app.api.routes.screen import router as screen_router
from app.api.routes.settings import router as settings_router
from app.api.routes.signals import router as signals_router
from app.api.routes.strategy import router as strategy_router
from app.api.routes.universe import router as universe_router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.signals.scheduler import scheduler_snapshot, start_scheduler, stop_scheduler


STATIC_DIR = Path(__file__).resolve().parent / "web" / "static"


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create the FastAPI application."""
    active_settings = settings or get_settings()
    configure_logging(active_settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        scheduler = start_scheduler(app.state.settings)
        try:
            yield
        finally:
            stop_scheduler(scheduler)

    app = FastAPI(title=active_settings.app.name, lifespan=lifespan)
    app.state.settings = active_settings
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(amv_router)
    app.include_router(assets_router)
    app.include_router(backtest_router)
    app.include_router(backtests_router)
    app.include_router(chart_router)
    app.include_router(data_router)
    app.include_router(portfolio_backtest_router)
    app.include_router(portfolio_strategies_router)
    app.include_router(factors_router)
    app.include_router(screener_router)
    app.include_router(screen_router)
    app.include_router(settings_router)
    app.include_router(signals_router)
    app.include_router(strategy_router)
    app.include_router(universe_router)

    @app.get("/app", include_in_schema=False)
    def frontend_app() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/health", tags=["system"])
    def health_check() -> dict[str, object]:
        return {
            "status": "ok",
            "app": active_settings.app.name,
            "env": active_settings.app.env,
            "scheduler": scheduler_snapshot(),
        }

    return app


app = create_app()
