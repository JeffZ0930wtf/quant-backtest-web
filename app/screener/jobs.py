"""选股任务：把一次截面筛选放到后台线程里跑，前端轮询进度。

为什么需要它：冷启动跑一遍全 A（约 5600 只）要几十秒，同步 HTTP 请求期间浏览器
既看不到进度也没法取消。这里只做最小可用版本：内存任务表 + 线程 + 进度回调。
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

#: 任务完成后保留多久（秒），够前端取一次结果即可
JOB_TTL_SECONDS = 900.0


@dataclass
class ScreenJob:
    job_id: str
    status: str = "running"  # running | done | error
    done: int = 0
    total: int = 0
    started_at: float = field(default_factory=time.time)
    finished_at: Optional[float] = None
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None

    def advance(self, done: int, total: int) -> None:
        self.done = int(done)
        self.total = int(total)

    def snapshot(self) -> Dict[str, Any]:
        now = self.finished_at or time.time()
        payload: Dict[str, Any] = {
            "job_id": self.job_id,
            "status": self.status,
            "done": self.done,
            "total": self.total,
            "progress": round(self.done / self.total, 4) if self.total else 0.0,
            "elapsed_ms": int((now - self.started_at) * 1000),
        }
        if self.status == "error":
            payload["error"] = self.error or "选股失败"
        if self.status == "done" and self.result is not None:
            payload["result"] = self.result
        return payload


class ScreenJobRegistry:
    def __init__(self, ttl_seconds: float = JOB_TTL_SECONDS) -> None:
        self._jobs: Dict[str, ScreenJob] = {}
        self._lock = threading.Lock()
        self._ttl = ttl_seconds

    def start(self, runner: Callable[[ScreenJob], Dict[str, Any]]) -> ScreenJob:
        job = ScreenJob(job_id=uuid.uuid4().hex[:12])
        self._prune()
        with self._lock:
            self._jobs[job.job_id] = job

        def _work() -> None:
            try:
                job.result = runner(job)
                job.status = "done"
            except Exception as exc:  # noqa: BLE001 - 任务线程里的异常要带回前端
                job.error = str(exc) or exc.__class__.__name__
                job.status = "error"
            finally:
                job.finished_at = time.time()

        threading.Thread(target=_work, name=f"screen-{job.job_id}", daemon=True).start()
        return job

    def get(self, job_id: str) -> Optional[ScreenJob]:
        with self._lock:
            return self._jobs.get(job_id)

    def _prune(self) -> None:
        now = time.time()
        with self._lock:
            stale = [
                key
                for key, job in self._jobs.items()
                if job.finished_at is not None and now - job.finished_at > self._ttl
            ]
            for key in stale:
                self._jobs.pop(key, None)


#: 进程内单例（uvicorn 单进程部署）
screen_jobs = ScreenJobRegistry()
