from __future__ import annotations

import sys

from loguru import logger

from app.core.config import Settings


def configure_logging(settings: Settings) -> None:
    logger.remove()
    logger.add(
        sys.stderr,
        level="DEBUG" if settings.app.env == "development" else "INFO",
        enqueue=True,
        backtrace=settings.app.env == "development",
        diagnose=settings.app.env == "development",
    )
