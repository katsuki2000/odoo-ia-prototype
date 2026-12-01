import threading
import time

import pytest

from engine.core.schemas import AssistantResponse
from engine.core.session.ask_jobs import AskJobStore, JobCapacityError


def _answer(text="done"):
    return AssistantResponse(answer=text, confidence=1.0)


def _wait_until_finished(poll, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = poll()
        if job is not None and job.status != "pending":
            return job
        time.sleep(0.01)
    raise AssertionError("job still pending")


@pytest.fixture
def store():
    return AskJobStore(workers=2, max_pending=2, ttl_seconds=60)


def test_job_is_pending_until_the_work_returns_then_done(store):
    release = threading.Event()
    job_id = store.submit(7, "question", lambda: release.wait(5) and _answer("hello"))
    assert store.get(job_id, 7).status == "pending"
    release.set()
    job = _wait_until_finished(lambda: store.get(job_id, 7))
    assert (job.status, job.result.answer, job.question) == ("done", "hello", "question")
    assert job.elapsed_ms >= 0


def test_job_owned_by_someone_else_or_unknown_is_not_returned(store):
    job_id = store.submit(7, "question", _answer)
    assert store.get(job_id, 8) is None
    assert store.get("unknown", 7) is None


def test_failed_work_ends_the_job_in_error_without_a_result(store):
    def failing():
        raise ValueError("private detail")

    job_id = store.submit(7, "question", failing)
    job = _wait_until_finished(lambda: store.get(job_id, 7))
    assert (job.status, job.result) == ("error", None)


def test_every_submission_gets_its_own_job(store):
    assert store.submit(7, "question", _answer) != store.submit(7, "question", _answer)


def test_capacity_counts_only_pending_jobs(store):
    release = threading.Event()
    blocked = lambda: release.wait(5) and _answer()
    first, second = store.submit(7, "question", blocked), store.submit(7, "question", blocked)
    with pytest.raises(JobCapacityError):
        store.submit(7, "question", _answer)
    release.set()
    _wait_until_finished(lambda: store.get(first, 7))
    _wait_until_finished(lambda: store.get(second, 7))
    store.submit(7, "question", _answer)


def test_expired_job_is_dropped():
    expiring = AskJobStore(workers=1, max_pending=2, ttl_seconds=0)
    job_id = expiring.submit(7, "question", _answer)
    time.sleep(0.01)
    assert expiring.get(job_id, 7) is None
