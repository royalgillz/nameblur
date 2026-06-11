import threading
import time

from nameblur.jobs import JobManager


def test_job_runs_and_collects_events():
    jm = JobManager()

    def work(job):
        for i in range(3):
            job.emit("log", message=f"step {i}")
        return {"answer": 42}

    job = jm.start("analyze", work)
    events = list(job.follow())
    assert job.status == "done"
    assert job.result == {"answer": 42}
    types = [e.type for e in events]
    assert types == ["log", "log", "log", "result"]
    assert events[0].data["message"] == "step 0"


def test_follow_resumes_after_seq():
    jm = JobManager()

    def work(job):
        for i in range(5):
            job.emit("log", message=str(i))
        return {}

    job = jm.start("analyze", work)
    list(job.follow())  # drain once
    # a reconnecting client replays only what it missed
    tail = list(job.follow(after=2))
    assert [e.data.get("message") for e in tail if e.type == "log"] == ["3", "4"]


def test_cancel_unwinds_job():
    jm = JobManager()
    started = threading.Event()

    def work(job):
        started.set()
        for _ in range(200):
            job.check_cancelled()
            time.sleep(0.01)
        return {}

    job = jm.start("apply", work)
    assert started.wait(2.0)
    assert jm.cancel(job.id)
    for _ in range(100):
        if job.status == "cancelled":
            break
        time.sleep(0.02)
    assert job.status == "cancelled"
    assert not jm.cancel(job.id)  # already terminal


def test_error_is_captured():
    jm = JobManager()

    def work(job):
        raise ValueError("boom")

    job = jm.start("analyze", work)
    events = list(job.follow())
    assert job.status == "error"
    assert "ValueError: boom" in job.error
    assert events[-1].type == "error"
