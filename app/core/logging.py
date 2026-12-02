from __future__ import annotations

import sys

from loguru import logger

from app.core.config import Settings


def configure_logging(settings: Settings) -> None:
    """Configure stderr logging.

    ``enqueue=True`` makes loguru spawn a multiprocessing queue, which needs to
    create a named pipe.  That is unavailable in restricted sandboxes (and on
    some locked-down Windows setups), so fall back to a synchronous sink
    instead of crashing at import time.
    """
    logger.remove()
    options = {
        "level": "DEBUG" if settings.app.env == "development" else "INFO",
        "backtrace": settings.app.env == "development",
        "diagnose": settings.app.env == "development",
    }
    try:
        logger.add(sys.stderr, enqueue=True, **options)
    except (PermissionError, OSError):
        logger.add(sys.stderr, enqueue=False, **options)
