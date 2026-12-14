"""Compatibility entrypoint for the historical daily update command."""

from pathlib import Path
import runpy


if __name__ == "__main__":
    runpy.run_path(
        str(Path(__file__).resolve().parent / "ingestion" / "daily_update.py"),
        run_name="__main__",
    )
