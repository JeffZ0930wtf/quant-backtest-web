"""选股任务（进度条 + 全量返回）的回归测试。"""

from __future__ import annotations

import time

import pandas as pd
from fastapi.testclient import TestClient

from app.main import create_app
from app.screener.jobs import ScreenJobRegistry
from app.screener.screen import PanelScreener

DATES = [f"202001{day:02d}" for day in range(1, 21)]


class DictLoader:
    def __init__(self, frames):
        self.frames = dict(frames)
        self.codes = sorted(self.frames)

    def __call__(self, code):
        frame = self.frames.get(code)
        return None if frame is None else frame.copy()


def _bars(closes):
    rows = []
    previous = None
    for index, close in enumerate(closes):
        open_price = previous if previous is not None else close
        rows.append(
            {
                "trade_date": DATES[index],
                "open": open_price,
                "high": max(open_price, close),
                "low": min(open_price, close),
                "close": close,
                "volume": 1_000_000.0,
                "amount": close * 1_000_000.0,
            }
        )
        previous = close
    return pd.DataFrame(rows)


def _screener(count=120):
    frames = {
        f"{index:06d}.SZ": _bars([10.0 + 0.1 * index + 0.01 * step for step in range(20)])
        for index in range(1, count + 1)
    }
    return PanelScreener(loader=DictLoader(frames))


def test_screen_limit_none_returns_every_match():
    screener = _screener(120)
    full = screener.screen("20200120", "close", universe="local", order_by="score desc", use_cache=False)
    assert full.count == 120
    assert len(full.rows) == 120

    capped = screener.screen("20200120", "close", universe="local", order_by="score desc", limit=10, use_cache=False)
    assert capped.count == 120
    assert len(capped.rows) == 10


def test_screen_reports_progress():
    screener = _screener(90)
    seen = []
    screener.screen(
        "20200120",
        "close",
        universe="local",
        use_cache=False,
        progress=lambda done, total: seen.append((done, total)),
    )
    assert seen[0][0] == 0
    assert seen[0][1] == 90
    assert seen[-1][0] <= 90
    assert all(total == 90 for _, total in seen)


def test_job_registry_returns_result_and_progress():
    registry = ScreenJobRegistry(ttl_seconds=30)

    def runner(job):
        job.advance(5, 10)
        return {"count": 3, "rows": []}

    job = registry.start(runner)
    snapshot = None
    for _ in range(200):
        snapshot = job.snapshot()
        if snapshot["status"] != "running":
            break
        time.sleep(0.01)
    assert snapshot is not None
    assert snapshot["status"] == "done"
    assert snapshot["result"] == {"count": 3, "rows": []}
    assert snapshot["elapsed_ms"] >= 0


def test_job_registry_captures_error():
    registry = ScreenJobRegistry(ttl_seconds=30)

    def runner(job):
        raise ValueError("表达式有误：坏掉了")

    job = registry.start(runner)
    for _ in range(200):
        if job.status != "running":
            break
        time.sleep(0.01)
    snapshot = job.snapshot()
    assert snapshot["status"] == "error"
    assert "坏掉了" in snapshot["error"]


def test_screen_job_endpoints_validate_and_404():
    client = TestClient(create_app())
    assert client.get("/screen/jobs/not-a-job").status_code == 404
    response = client.post("/screen/jobs", json={"as_of": "20200120", "expression": ""})
    assert response.status_code == 400
    assert "preset" in response.json()["detail"]
