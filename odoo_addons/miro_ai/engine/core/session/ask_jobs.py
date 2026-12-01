"""In-memory store of asynchronous ask jobs (single process)."""

import logging
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Literal

from ..schemas import AssistantResponse
from ...config.settings import ASK_JOB_MAX_PENDING, ASK_JOB_TTL_SECONDS, ASK_JOB_WORKERS

logger = logging.getLogger(__name__)


class JobCapacityError(Exception):
    pass


@dataclass
class AskJob:
    owner_uid: int
    question: str
    started_at: float = field(default_factory=time.monotonic)
    finished_at: float | None = None
    result: AssistantResponse | None = None
    failed: bool = False

    @property
    def status(self) -> Literal['pending', 'done', 'error']:
        if self.finished_at is None:
            return 'pending'
        return 'error' if self.failed else 'done'

    @property
    def elapsed_ms(self) -> int:
        return int(((self.finished_at or time.monotonic()) - self.started_at) * 1000)


class AskJobStore:
    def __init__(self, workers: int, max_pending: int, ttl_seconds: float):
        self._jobs: dict[str, AskJob] = {}
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix='ask-job')
        self._max_pending = max_pending
        self._ttl_seconds = ttl_seconds

    def submit(self, owner_uid: int, question: str, work: Callable[[], AssistantResponse]) -> str:
        """Run the work in the background and return the id of its job."""
        job_id = uuid.uuid4().hex
        with self._lock:
            self._drop_expired()
            if sum(job.status == 'pending' for job in self._jobs.values()) >= self._max_pending:
                raise JobCapacityError()
            job = self._jobs[job_id] = AskJob(owner_uid, question)
        self._executor.submit(self._run, job, work)
        return job_id

    def get(self, job_id: str, owner_uid: int) -> AskJob | None:
        """The job, or None when unknown, expired or owned by someone else."""
        with self._lock:
            self._drop_expired()
            job = self._jobs.get(job_id)
        return job if job is not None and job.owner_uid == owner_uid else None

    def _run(self, job: AskJob, work: Callable[[], AssistantResponse]) -> None:
        result, failed = None, False
        try:
            result = work()
        except Exception:
            logger.exception('Ask job failed.')
            failed = True
        with self._lock:
            job.result, job.failed, job.finished_at = result, failed, time.monotonic()

    def _drop_expired(self) -> None:
        limit = time.monotonic() - self._ttl_seconds
        for job_id in [key for key, job in self._jobs.items() if job.started_at < limit]:
            del self._jobs[job_id]


ask_jobs = AskJobStore(ASK_JOB_WORKERS, ASK_JOB_MAX_PENDING, ASK_JOB_TTL_SECONDS)
