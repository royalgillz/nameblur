"""Background jobs for the UI server: one thread per job, events out via SSE.

A job is a function running in a daemon thread that reports progress by
emitting events. Subscribers (the SSE endpoint) replay the event log from any
sequence number and then follow along live, so a reconnecting client never
loses progress messages. Cancellation and pausing are cooperative: the job
function (and the pipeline callbacks it installs) calls `job.check_cancelled()`
at safe points, which raises on cancel and blocks while paused.
"""

from __future__ import annotations

import threading
import traceback
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

TERMINAL_STATES = {"done", "error", "cancelled"}


class JobCancelled(Exception):
    """Raised inside a job to unwind when the user cancelled it."""


@dataclass
class JobEvent:
    seq: int
    type: str  # progress | log | result | error | cancelled
    data: dict[str, Any]


@dataclass
class Job:
    id: str
    kind: str  # analyze | apply
    status: str = "running"
    events: list[JobEvent] = field(default_factory=list)
    result: dict[str, Any] | None = None
    error: str | None = None
    _cond: threading.Condition = field(default_factory=threading.Condition)
    _cancel: threading.Event = field(default_factory=threading.Event)
    _pause: threading.Event = field(default_factory=threading.Event)

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    @property
    def paused(self) -> bool:
        return self._pause.is_set()

    def check_cancelled(self) -> None:
        """Raise if cancelled; park here while paused (cancel still wins)."""
        while self._pause.is_set():
            if self._cancel.wait(timeout=0.2):
                break
        if self._cancel.is_set():
            raise JobCancelled()

    def emit(self, type: str, **data: Any) -> None:
        with self._cond:
            self.events.append(JobEvent(seq=len(self.events), type=type, data=data))
            self._cond.notify_all()

    def follow(self, after: int = -1, poll_s: float = 1.0) -> Iterator[JobEvent]:
        """Yield events with seq > after until the job reaches a terminal state
        and the log is drained. Safe to call from multiple subscribers."""
        next_seq = after + 1
        while True:
            with self._cond:
                while len(self.events) <= next_seq and self.status not in TERMINAL_STATES:
                    self._cond.wait(timeout=poll_s)
                batch = self.events[next_seq:]
                finished = self.status in TERMINAL_STATES
            for ev in batch:
                yield ev
            next_seq += len(batch)
            if finished and not batch:
                return

    def _finish(self, status: str, *, result: dict | None = None, error: str | None = None):
        with self._cond:
            self.status = status
            self.result = result
            self.error = error
            self._cond.notify_all()


class JobManager:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def start(self, kind: str, fn: Callable[[Job], dict[str, Any]]) -> Job:
        """Run fn(job) in a daemon thread. Its return value becomes the job
        result; raising JobCancelled marks the job cancelled."""
        job = Job(id=uuid.uuid4().hex[:12], kind=kind)
        with self._lock:
            self._jobs[job.id] = job

        def run() -> None:
            # Emit the final event before flipping to a terminal status, so a
            # follower can't observe "finished" with the last event missing.
            try:
                result = fn(job)
            except JobCancelled:
                job.emit("cancelled")
                job._finish("cancelled")
            except Exception as exc:  # surfaced to the UI, so keep the message
                error = f"{type(exc).__name__}: {exc}"
                job.emit("error", message=error, trace=traceback.format_exc())
                job._finish("error", error=error)
            else:
                job.emit("result", **(result or {}))
                job._finish("done", result=result)

        threading.Thread(target=run, name=f"job-{kind}-{job.id}", daemon=True).start()
        return job

    def cancel(self, job_id: str) -> bool:
        job = self.get(job_id)
        if job is None or job.status in TERMINAL_STATES:
            return False
        job._cancel.set()
        job.emit("log", message="cancelling...")
        return True

    def set_paused(self, job_id: str, paused: bool) -> bool:
        job = self.get(job_id)
        if job is None or job.status in TERMINAL_STATES:
            return False
        if paused:
            job._pause.set()
        else:
            job._pause.clear()
        job.emit("state", paused=paused)
        return True
