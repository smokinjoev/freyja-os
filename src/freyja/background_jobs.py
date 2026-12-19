import asyncio
from collections import OrderedDict
from datetime import UTC, datetime
from typing import Awaitable, Callable, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


class BackgroundJob(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str = Field(default_factory=lambda: str(uuid4()))
    status: Literal["queued", "running", "completed", "failed"] = "queued"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    request_id: str
    result: dict | None = None
    error: str | None = None


class BackgroundJobManager:
    """Small process-local queue for slow inference work.

    This deliberately stores no prompt text. Connectors can submit work, keep
    serving the user, and poll by job ID while Vulcan runs in the background.
    """

    def __init__(self, max_retained: int = 100) -> None:
        self.max_retained = max(1, max_retained)
        self._jobs: OrderedDict[str, BackgroundJob] = OrderedDict()
        self._lock = asyncio.Lock()

    async def submit(self, request_id: str, work: Callable[[], Awaitable[dict]]) -> BackgroundJob:
        job = BackgroundJob(request_id=request_id)
        async with self._lock:
            self._jobs[job.job_id] = job
            self._trim_completed()
        asyncio.create_task(self._run(job.job_id, work))
        return job.model_copy(deep=True)

    async def get(self, job_id: str) -> BackgroundJob | None:
        async with self._lock:
            job = self._jobs.get(job_id)
            return job.model_copy(deep=True) if job else None

    async def latest(self) -> BackgroundJob | None:
        async with self._lock:
            if not self._jobs:
                return None
            job = next(reversed(self._jobs.values()))
            return job.model_copy(deep=True)

    async def _run(self, job_id: str, work: Callable[[], Awaitable[dict]]) -> None:
        await self._update(job_id, status="running")
        try:
            result = await work()
        except Exception as exc:
            await self._update(job_id, status="failed", error=type(exc).__name__)
            return
        await self._update(job_id, status="completed", result=result)

    async def _update(self, job_id: str, **changes: object) -> None:
        async with self._lock:
            job = self._jobs[job_id]
            updated = job.model_copy(update={**changes, "updated_at": datetime.now(UTC)})
            self._jobs[job_id] = updated
            self._trim_completed()

    def _trim_completed(self) -> None:
        while len(self._jobs) > self.max_retained:
            removable = next(
                (key for key, value in self._jobs.items() if value.status in {"completed", "failed"}),
                None,
            )
            if removable is None:
                return
            del self._jobs[removable]
