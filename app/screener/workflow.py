"""Task-aware execution for expression screening and read-only saved results."""

from __future__ import annotations

import json
import os
import re
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.assets.normalization import normalize_stock_code
from app.core.config import PROJECT_ROOT, Settings
from app.screener.requests import ScreenRequest, resolve_expression, validate_screen_request
from app.screener.screen import build_screener
from app.tasks.service import TaskService

_SCREEN_ID = re.compile(r"^scr_[0-9a-f]{32}$")


@dataclass(frozen=True)
class ScreenTaskContext:
    service: TaskService
    task_id: str
    screen_id: str


@dataclass(frozen=True)
class ScreenOutcome:
    screen_id: str
    task_id: str
    mode: str
    as_of: str
    payload: dict[str, Any]
    selection_snapshot: dict[str, Any]
    plan_id: str | None = None
    plan_revision: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return json.loads(json.dumps({
            "schema_version": 1,
            "screen_id": self.screen_id,
            "task_id": self.task_id,
            "mode": self.mode,
            "as_of": self.as_of,
            "plan_id": self.plan_id,
            "plan_revision": self.plan_revision,
            "payload": self.payload,
            "selection_snapshot": self.selection_snapshot,
        }, ensure_ascii=False, allow_nan=False))


class ScreenWorkflow:
    def __init__(self, settings: Settings, tasks: TaskService) -> None:
        self.settings = settings
        self.tasks = tasks

    def run(
        self,
        mode: str,
        request: dict[str, Any],
        *,
        task: ScreenTaskContext | None = None,
        plan_id: str | None = None,
        revision: str | None = None,
    ) -> ScreenOutcome:
        if mode != "expression":
            raise ValueError("only expression screening is available")
        parsed = validate_screen_request(mode, request)
        if not isinstance(parsed, ScreenRequest):
            raise ValueError("invalid expression screen request")
        effective_request = parsed.model_dump(mode="json")
        as_of = effective_request["as_of"]
        if task is None:
            screen_id = f"scr_{uuid.uuid4().hex}"
            record = self.tasks.create(
                "screen",
                {"mode": mode, "screen_id": screen_id, "as_of": as_of,
                 "plan_id": plan_id, "plan_revision": revision},
                legacy_ref={"kind": "screen", "id": screen_id},
            )
            task = ScreenTaskContext(self.tasks, record.task_id, screen_id)
        elif not _SCREEN_ID.fullmatch(task.screen_id):
            raise ValueError("invalid screen identifier")

        service = task.service
        result_path = _screen_result_path(self.settings, task.screen_id)
        result_written = False
        try:
            service.start(task.task_id)
            payload = self._run_expression(parsed, task)
            as_of = payload.get("as_of")
            assets = [normalize_stock_code(str(row["code"])).model_dump(mode="json")
                      for row in payload.get("rows", [])]
            selection_snapshot = {
                "screen_id": task.screen_id,
                "plan_id": plan_id,
                "plan_revision": revision,
                "mode": mode,
                "as_of": as_of,
                "universe_mode": "fixed",
                "assets": assets,
            }
            outcome = ScreenOutcome(
                screen_id=task.screen_id,
                task_id=task.task_id,
                mode=mode,
                as_of=str(as_of),
                payload=payload,
                selection_snapshot=selection_snapshot,
                plan_id=plan_id,
                plan_revision=revision,
            )
            _write_result(result_path, outcome.to_dict())
            result_written = True
            service.succeed(
                task.task_id,
                result_ref={"kind": "screen", "id": task.screen_id},
                summary={"screen_id": task.screen_id, "mode": mode, "as_of": as_of},
            )
            return outcome
        except Exception as exc:
            if result_written:
                try:
                    result_path.unlink()
                except OSError:
                    pass
            try:
                service.fail(task.task_id, exc)
            except Exception:
                pass
            raise

    def _run_expression(self, parsed: ScreenRequest, task: ScreenTaskContext) -> dict[str, Any]:
        screener = build_screener(getattr(self.settings.paths, "data_dir", None))
        result = screener.screen(
            parsed.as_of,
            resolve_expression(parsed),
            universe=parsed.universe,
            order_by=parsed.order_by,
            limit=parsed.limit,
            params=parsed.params,
            exclude_st=parsed.exclude_st,
            exclude_suspended=parsed.exclude_suspended,
            tradable=parsed.tradable,
            fields=parsed.fields,
            boards=parsed.boards,
            exclude_boards=parsed.exclude_boards,
            preset=(parsed.preset or "").strip() or None,
            progress=lambda done, total: task.service.progress(task.task_id, int(done), int(total), "筛选中"),
        )
        payload = result.to_dict()
        payload["local_codes"] = len(screener.local_codes())
        return payload


def load_screen_result(settings: Settings, screen_id: str) -> dict[str, Any] | None:
    if not isinstance(screen_id, str) or not _SCREEN_ID.fullmatch(screen_id):
        return None
    path = _screen_result_path(settings, screen_id)
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    if (
        not isinstance(document, dict)
        or document.get("schema_version") != 1
        or document.get("screen_id") != screen_id
        or not isinstance(document.get("payload"), dict)
        or not isinstance(document.get("selection_snapshot"), dict)
    ):
        return None
    return document


def _screen_result_path(settings: Settings, screen_id: str) -> Path:
    root = Path(settings.paths.result_dir).expanduser()
    if not root.is_absolute():
        root = Path(PROJECT_ROOT) / root
    return root.absolute() / "screens" / f"{screen_id}.json"


def _write_result(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent,
                                         prefix=f".{path.name}.", suffix=".tmp", delete=False) as handle:
            temporary = handle.name
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass