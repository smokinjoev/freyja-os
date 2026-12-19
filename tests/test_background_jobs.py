import asyncio

from freyja.background_jobs import BackgroundJobManager


async def test_background_job_completes_without_blocking_submit() -> None:
    manager = BackgroundJobManager(max_retained=10)
    release = asyncio.Event()

    async def work() -> dict:
        await release.wait()
        return {"response": "finished"}

    job = await manager.submit("request-1", work)
    assert job.status == "queued"

    await asyncio.sleep(0)
    running = await manager.get(job.job_id)
    assert running is not None
    assert running.status == "running"

    release.set()
    await asyncio.sleep(0)
    completed = await manager.get(job.job_id)
    assert completed is not None
    assert completed.status == "completed"
    assert completed.result == {"response": "finished"}


async def test_background_job_exposes_only_exception_type() -> None:
    manager = BackgroundJobManager()

    async def work() -> dict:
        raise RuntimeError("Authorization: Bearer secret")

    job = await manager.submit("request-2", work)
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    failed = await manager.get(job.job_id)
    assert failed is not None
    assert failed.status == "failed"
    assert failed.error == "RuntimeError"
    assert "secret" not in failed.model_dump_json()
