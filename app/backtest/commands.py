from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RunCommand:
    entry: str
    payload: dict[str, Any]
    persist: bool = True
    configuration_id: str | None = None
    revision: str | None = None
    allow_source_drift: bool = False
    replay_context: dict[str, Any] | None = None
    source_guard: dict[str, Any] | None = None
    replay_validation: dict[str, Any] | None = None
    prepared_settings: Any | None = None


@dataclass(frozen=True)
class RunOutcome:
    payload: dict[str, Any]
    backtest_id: str | None
    task_id: str


class BacktestCancelled(Exception):
    """Raised at an execution checkpoint after a user requests cancellation."""


class ExecutionError(Exception):
    def __init__(
        self,
        status_code: int,
        response_body: dict[str, Any],
        *,
        task_id: str | None = None,
        backtest_id: str | None = None,
    ) -> None:
        self.status_code = status_code
        self.response_body = response_body
        self.task_id = task_id
        self.backtest_id = backtest_id
        detail = response_body.get("detail", "Backtest execution failed")
        super().__init__(str(detail))
