"""Run a pipeline stage on a background thread and keep its log readable.

The console needs long operations (downloading an episode, rendering eight
reels) to run without blocking the browser, and it needs their output live.
"""

from __future__ import annotations

import io
import threading
import time
import traceback
import uuid
from contextlib import redirect_stdout
from typing import Any, Callable

_LOCK = threading.Lock()
_JOBS: dict[str, dict[str, Any]] = {}
MAX_KEPT = 40


class _Tee(io.TextIOBase):
    """Collect printed output into a job's log, line by line."""

    def __init__(self, job_id: str) -> None:
        self.job_id = job_id
        self._buf = ""

    def write(self, text: str) -> int:
        self._buf += text
        while "\n" in self._buf:
            line, _, self._buf = self._buf.partition("\n")
            append(self.job_id, line)
        return len(text)

    def flush(self) -> None:
        if self._buf:
            append(self.job_id, self._buf)
            self._buf = ""


def append(job_id: str, line: str) -> None:
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is not None:
            job["log"].append(line)


def start(label: str, fn: Callable[[], Any], *, context: dict[str, Any] | None = None) -> str:
    job_id = uuid.uuid4().hex[:12]
    with _LOCK:
        _JOBS[job_id] = {
            "id": job_id, "label": label, "status": "running", "log": [],
            "started": time.time(), "finished": None, "error": None,
            "context": context or {},
        }
        # keep the registry from growing without bound
        if len(_JOBS) > MAX_KEPT:
            for stale in sorted(_JOBS.values(), key=lambda j: j["started"])[:-MAX_KEPT]:
                if stale["status"] != "running":
                    _JOBS.pop(stale["id"], None)

    def runner() -> None:
        tee = _Tee(job_id)
        try:
            with redirect_stdout(tee):
                fn()
            tee.flush()
            status, error = "done", None
        except Exception as exc:  # noqa: BLE001 - surfaced in the console
            tee.flush()
            append(job_id, "")
            append(job_id, f"ERROR: {exc}")
            for line in traceback.format_exc().splitlines()[-12:]:
                append(job_id, "  " + line)
            status, error = "failed", str(exc)
        with _LOCK:
            job = _JOBS.get(job_id)
            if job is not None:
                job["status"] = status
                job["error"] = error
                job["finished"] = time.time()

    threading.Thread(target=runner, daemon=True, name=f"job-{job_id}").start()
    return job_id


def get(job_id: str) -> dict[str, Any] | None:
    with _LOCK:
        job = _JOBS.get(job_id)
        return dict(job, log=list(job["log"])) if job else None


def recent(limit: int = 8) -> list[dict[str, Any]]:
    with _LOCK:
        jobs = sorted(_JOBS.values(), key=lambda j: -j["started"])[:limit]
        return [{k: v for k, v in j.items() if k != "log"} | {"lines": len(j["log"])}
                for j in jobs]


def running() -> bool:
    with _LOCK:
        return any(j["status"] == "running" for j in _JOBS.values())
