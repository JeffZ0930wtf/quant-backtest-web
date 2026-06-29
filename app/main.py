from fastapi import FastAPI

from app.api.routes.backtests import router as backtests_router
from app.api.routes.data import router as data_router
from app.api.routes.strategy import router as strategy_router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create the FastAPI application."""
    active_settings = settings or get_settings()
    configure_logging(active_settings)

    app = FastAPI(title=active_settings.app.name)
    app.state.settings = active_settings
    app.include_router(backtests_router)
    app.include_router(data_router)
    app.include_router(strategy_router)

    @app.get("/health", tags=["system"])
    def health_check() -> dict[str, str]:
        return {
            "status": "ok",
            "app": active_settings.app.name,
            "env": active_settings.app.env,
        }

    return app


app = create_app()
