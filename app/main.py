from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes.amv import router as amv_router
from app.api.routes.assets import router as assets_router
from app.api.routes.backtest_execution import router as backtest_execution_router
from app.api.routes.chart import router as chart_router
from app.api.routes.data import router as data_router
from app.api.routes.data_maintenance import router as data_maintenance_router
from app.api.routes.expression_screening import router as expression_screening_router
from app.api.routes.factor_screening import (
    factors_router,
    router as factor_screening_router,
)
from app.api.routes.legacy_strategy_api import router as legacy_strategy_api_router
from app.api.routes.portfolio_execution_api import router as portfolio_execution_router
from app.api.routes.portfolio_rule_api import router as portfolio_rule_router
from app.api.routes.run_history import router as run_history_router
from app.api.routes.settings import router as settings_router
from app.api.routes.screen_plans import router as screen_plans_router
from app.api.routes.tasks import router as tasks_router
from app.api.routes.signals import router as signals_router
from app.api.routes.strategy_library import router as strategy_library_router
from app.api.routes.strategy_configurations import router as strategy_configurations_router
from app.api.routes.universe import router as universe_router
from app.backtest.execution import BacktestExecutionService
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.tasks.service import TaskService
from app.signals.scheduler import scheduler_snapshot, start_scheduler, stop_scheduler


STATIC_DIR = Path(__file__).resolve().parent / "web" / "static"


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create the FastAPI application."""
    active_settings = settings or get_settings()
    configure_logging(active_settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.task_service.reconcile_interrupted()
        scheduler = start_scheduler(app.state.settings)
        try:
            yield
        finally:
            app.state.backtest_execution_service.shutdown(wait=False)
            stop_scheduler(scheduler)

    app = FastAPI(title=active_settings.app.name, lifespan=lifespan)
    app.state.settings = active_settings
    app.state.task_service = TaskService(active_settings.paths.result_dir)
    app.state.backtest_execution_service = BacktestExecutionService(
        active_settings,
        app.state.task_service,
    )
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(amv_router)
    app.include_router(assets_router)
    app.include_router(backtest_execution_router)
    app.include_router(strategy_library_router)
    app.include_router(strategy_configurations_router)
    app.include_router(run_history_router)
    app.include_router(chart_router)
    app.include_router(data_router)
    app.include_router(data_maintenance_router)
    app.include_router(portfolio_execution_router)
    app.include_router(portfolio_rule_router)
    app.include_router(factors_router)
    app.include_router(factor_screening_router)
    app.include_router(expression_screening_router)
    app.include_router(screen_plans_router)
    app.include_router(settings_router)
    app.include_router(signals_router)
    app.include_router(tasks_router)
    app.include_router(legacy_strategy_api_router)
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
