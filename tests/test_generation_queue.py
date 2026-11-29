import asyncio
from datetime import timedelta
from typing import Any, Dict, List
from unittest import mock
from uuid import UUID, uuid4

from fastapi import BackgroundTasks
from httpx import AsyncClient
from sqlalchemy import select, update
from support import register_and_verify

from app.core.config import settings
from app.core.time import utcnow
from app.db.session import AsyncSessionLocal
from app.models.classroom import GenerationJob
from app.models.course import Course
from app.services import generation_jobs
from app.services import generation_queue as queue_module
from app.services.generation_queue import GenerationQueue, schedule_generation_job

API = settings.api_v1_prefix

# Only one active job may exist per (owner, course, kind), so a multi-job
# fixture has to spread the jobs over different kinds.
JOB_KINDS = (
    generation_jobs.JOB_KIND_CLASSROOM,
    generation_jobs.JOB_KIND_NARRATION,
    generation_jobs.JOB_KIND_IMAGE,
    generation_jobs.JOB_KIND_EXPORT,
)


async def seed_jobs(
    client: AsyncClient, count: int, email: str = "queue@example.com"
) -> List[UUID]:
    registered = await register_and_verify(client, email)
    headers = {"Authorization": "Bearer " + registered.json()["access_token"]}
    created = await client.post(
        f"{API}/courses",
        headers=headers,
        json={"title": "Queue course", "description": "Generation queue fixture"},
    )
    assert created.status_code == 201, created.text
    course_id = UUID(created.json()["id"])
    job_ids: List[UUID] = []
    async with AsyncSessionLocal() as session:
        owner_id = await session.scalar(
            select(Course.owner_id).where(Course.id == course_id)
        )
        for index in range(count):
            job = GenerationJob(
                owner_id=owner_id,
                course_id=course_id,
                kind=JOB_KINDS[index % len(JOB_KINDS)],
                status="queued",
                message="Queued",
            )
            session.add(job)
            await session.flush()
            job_ids.append(job.id)
        await session.commit()
    return job_ids


async def mark_running_stale(
    job_id: UUID, *, attempts: int, age_seconds: int
) -> None:
    stale_at = utcnow() - timedelta(seconds=age_seconds)
    async with AsyncSessionLocal() as session:
        await session.execute(
            update(GenerationJob)
            .where(GenerationJob.id == job_id)
            .values(
                status="running",
                progress=30,
                started_at=stale_at,
                updated_at=stale_at,
                payload={"attempts": attempts},
            )
        )
        await session.commit()


async def test_claim_next_marks_job_running(client: AsyncClient) -> None:
    job_ids = await seed_jobs(client, 1, "queue-claim@example.com")
    queue = GenerationQueue(concurrency=1, poll_seconds=0.1)

    claimed = await queue.claim_next()

    assert claimed is not None
    assert claimed.id == job_ids[0]
    assert claimed.status == "running"
    assert claimed.started_at is not None
    assert await queue.claim_next() is None

    async with AsyncSessionLocal() as session:
        stored = await session.get(GenerationJob, job_ids[0])
        assert stored is not None
        assert stored.status == "running"


async def test_concurrent_claims_never_share_a_job(client: AsyncClient) -> None:
    await seed_jobs(client, 1, "queue-lock@example.com")
    queue = GenerationQueue(concurrency=1, poll_seconds=0.1)

    claims = await asyncio.gather(
        queue.claim_next(),
        queue.claim_next(),
        queue.claim_next(),
    )

    assert len([claim for claim in claims if claim is not None]) == 1


async def test_worker_pool_enforces_concurrency_limit(
    client: AsyncClient, monkeypatch: Any
) -> None:
    await seed_jobs(client, 3, "queue-workers@example.com")
    state: Dict[str, int] = {"current": 0, "peak": 0, "finished": 0}

    async def fake_run(job_id: UUID, kind: str) -> None:
        state["current"] += 1
        state["peak"] = max(state["peak"], state["current"])
        await asyncio.sleep(0.05)
        async with AsyncSessionLocal() as session:
            await generation_jobs.complete_job(session, job_id, message="Done")
        state["current"] -= 1
        state["finished"] += 1

    monkeypatch.setattr(queue_module, "run_generation_job", fake_run)
    monkeypatch.setattr(settings, "generation_job_startup_grace_seconds", 60)
    queue = GenerationQueue(concurrency=1, poll_seconds=0.05)

    await queue.start()
    try:
        for _ in range(100):
            if state["finished"] == 3:
                break
            await asyncio.sleep(0.05)
    finally:
        await queue.stop()

    assert state["finished"] == 3
    assert state["peak"] == 1


def heartbeat_tasks() -> List[asyncio.Task]:
    return [
        task
        for task in asyncio.all_tasks()
        if getattr(task.get_coro(), "__name__", "") == "_heartbeat_loop"
    ]


async def job_status(job_id: UUID) -> str:
    async with AsyncSessionLocal() as session:
        status = await session.scalar(
            select(GenerationJob.status).where(GenerationJob.id == job_id)
        )
    return str(status)


async def test_worker_heartbeat_keeps_long_running_job_fresh(
    client: AsyncClient, monkeypatch: Any
) -> None:
    job_ids = await seed_jobs(client, 1, "queue-heartbeat@example.com")
    job_id = job_ids[0]
    monkeypatch.setattr(settings, "generation_job_startup_grace_seconds", 60)
    scanned: List[int] = []

    async def wait_for_fresh_beat(job_id: UUID) -> None:
        # recover_stale(60) reclaims anything older than a minute, so wait until a
        # beat has landed after the job was aged (the UPDATE may commit after the
        # first beat on a slow database).
        for _ in range(200):
            async with AsyncSessionLocal() as session:
                updated_at = await session.scalar(
                    select(GenerationJob.updated_at).where(GenerationJob.id == job_id)
                )
            if updated_at is not None and updated_at > utcnow() - timedelta(seconds=60):
                return
            await asyncio.sleep(0.02)
        raise AssertionError("no heartbeat refreshed the aged job")

    async def fake_run(job_id: UUID, kind: str) -> None:
        # The claim itself happened long ago as far as the stale scan is concerned.
        await mark_running_stale(job_id, attempts=0, age_seconds=120)
        await wait_for_fresh_beat(job_id)
        for _ in range(4):
            await asyncio.sleep(0.05)
            scanned.append(await queue.recover_stale(60))
        async with AsyncSessionLocal() as session:
            await generation_jobs.complete_job(session, job_id, message="Done")

    monkeypatch.setattr(queue_module, "run_generation_job", fake_run)
    queue = GenerationQueue(concurrency=1, poll_seconds=0.05, heartbeat_seconds=0.02)

    await queue.start()
    try:
        for _ in range(100):
            if await job_status(job_id) == "completed":
                break
            await asyncio.sleep(0.05)
    finally:
        await queue.stop()

    # A step that outlives the stale window is not reclaimed while its worker
    # keeps beating.
    assert scanned == [0, 0, 0, 0]
    assert await job_status(job_id) == "completed"


async def test_stale_scan_reclaims_job_when_heartbeat_is_silent(
    client: AsyncClient, monkeypatch: Any
) -> None:
    job_ids = await seed_jobs(client, 1, "queue-heartbeat-silent@example.com")
    job_id = job_ids[0]
    monkeypatch.setattr(settings, "generation_job_startup_grace_seconds", 60)
    scanned: List[int] = []

    async def fake_run(job_id: UUID, kind: str) -> None:
        await mark_running_stale(job_id, attempts=0, age_seconds=120)
        await asyncio.sleep(0.05)
        scanned.append(await queue.recover_stale(60))
        await asyncio.sleep(3600)

    monkeypatch.setattr(queue_module, "run_generation_job", fake_run)
    queue = GenerationQueue(concurrency=1, poll_seconds=0.05, heartbeat_seconds=1000.0)

    await queue.start()
    try:
        for _ in range(100):
            if scanned:
                break
            await asyncio.sleep(0.05)
    finally:
        await queue.stop()

    # Crash recovery still works when no heartbeat shows up.
    assert scanned == [1]
    assert await job_status(job_id) == "queued"


async def test_heartbeat_loop_refreshes_running_job_then_stops_when_requeued(
    client: AsyncClient, monkeypatch: Any
) -> None:
    job_ids = await seed_jobs(client, 1, "queue-heartbeat-loop@example.com")
    job_id = job_ids[0]
    await mark_running_stale(job_id, attempts=0, age_seconds=120)
    queue = GenerationQueue(concurrency=1, poll_seconds=0.1, heartbeat_seconds=0.02)
    heartbeat = asyncio.ensure_future(queue._heartbeat_loop(job_id))

    await asyncio.sleep(0.1)
    async with AsyncSessionLocal() as session:
        stored = await session.get(GenerationJob, job_id)
    assert stored is not None
    assert stored.status == "running"
    assert (utcnow() - stored.updated_at).total_seconds() < 60

    # configure_logging(force=True) strips pytest's caplog handler, so record the
    # warning through the logger object instead. The patch has to be armed before
    # the requeue lands, otherwise a fast beat may log before it is armed.
    with mock.patch.object(queue_module.logger, "warning") as warning:
        # Another instance reclaims the job: the loop must stop instead of
        # touching it.
        async with AsyncSessionLocal() as session:
            await session.execute(
                update(GenerationJob)
                .where(GenerationJob.id == job_id)
                .values(status="queued")
            )
            await session.commit()
            requeued_at = await session.scalar(
                select(GenerationJob.updated_at).where(GenerationJob.id == job_id)
            )
        await asyncio.wait_for(heartbeat, timeout=5)

    assert heartbeat.cancelled() is False
    warning.assert_called_once_with(
        "generation_job_heartbeat_stopped job_id=%s status=%s", job_id, "queued"
    )
    async with AsyncSessionLocal() as session:
        stored = await session.get(GenerationJob, job_id)
    assert stored is not None
    assert stored.status == "queued"
    assert stored.updated_at == requeued_at


async def test_heartbeat_task_is_gone_once_job_finishes(
    client: AsyncClient, monkeypatch: Any
) -> None:
    job_ids = await seed_jobs(client, 1, "queue-heartbeat-done@example.com")
    job_id = job_ids[0]
    monkeypatch.setattr(settings, "generation_job_startup_grace_seconds", 60)
    finished = asyncio.Event()

    async def fake_run(job_id: UUID, kind: str) -> None:
        async with AsyncSessionLocal() as session:
            await generation_jobs.complete_job(session, job_id, message="Done")
        finished.set()
        await asyncio.sleep(0.1)

    monkeypatch.setattr(queue_module, "run_generation_job", fake_run)
    queue = GenerationQueue(concurrency=1, poll_seconds=0.05, heartbeat_seconds=0.5)

    await queue.start()
    try:
        await asyncio.wait_for(finished.wait(), timeout=5)
        assert len(heartbeat_tasks()) == 1
        for _ in range(100):
            if not heartbeat_tasks():
                break
            await asyncio.sleep(0.05)
        assert heartbeat_tasks() == []
    finally:
        await queue.stop()

    assert await job_status(job_id) == "completed"


async def test_heartbeat_interval_defaults_to_a_third_of_the_stale_window(
    monkeypatch: Any,
) -> None:
    monkeypatch.setattr(settings, "generation_job_stale_seconds", 1800)
    assert GenerationQueue(concurrency=1, poll_seconds=0.1)._heartbeat_interval() == 30.0
    monkeypatch.setattr(settings, "generation_job_stale_seconds", 60)
    assert GenerationQueue(concurrency=1, poll_seconds=0.1)._heartbeat_interval() == 20.0
    explicit = GenerationQueue(concurrency=1, poll_seconds=0.1, heartbeat_seconds=0.05)
    assert explicit._heartbeat_interval() == 0.05


async def test_stale_running_job_is_requeued(client: AsyncClient) -> None:
    job_ids = await seed_jobs(client, 1, "queue-stale@example.com")
    await mark_running_stale(job_ids[0], attempts=0, age_seconds=120)
    queue = GenerationQueue(concurrency=1, poll_seconds=0.1)

    assert await queue.recover_stale(60) == 1

    async with AsyncSessionLocal() as session:
        stored = await session.get(GenerationJob, job_ids[0])
        assert stored is not None
        assert stored.status == "queued"
        assert stored.payload["attempts"] == 1
        assert stored.started_at is None
        assert stored.completed_at is None


async def test_fresh_running_job_is_left_alone(client: AsyncClient) -> None:
    job_ids = await seed_jobs(client, 1, "queue-fresh@example.com")
    await mark_running_stale(job_ids[0], attempts=0, age_seconds=5)
    queue = GenerationQueue(concurrency=1, poll_seconds=0.1)

    assert await queue.recover_stale(60) == 0

    async with AsyncSessionLocal() as session:
        stored = await session.get(GenerationJob, job_ids[0])
        assert stored is not None
        assert stored.status == "running"


async def test_stale_job_fails_after_max_attempts(
    client: AsyncClient, monkeypatch: Any
) -> None:
    monkeypatch.setattr(settings, "generation_job_max_attempts", 2)
    job_ids = await seed_jobs(client, 1, "queue-giveup@example.com")
    await mark_running_stale(job_ids[0], attempts=1, age_seconds=120)
    queue = GenerationQueue(concurrency=1, poll_seconds=0.1)

    assert await queue.recover_stale(60) == 0

    async with AsyncSessionLocal() as session:
        stored = await session.get(GenerationJob, job_ids[0])
        assert stored is not None
        assert stored.status == "failed"
        assert stored.error_code == "GENERATION_INTERRUPTED"
        assert stored.payload["attempts"] == 2


async def test_schedule_wakes_the_worker_pool(monkeypatch: Any) -> None:
    monkeypatch.setattr(settings, "generation_queue_enabled", True)
    monkeypatch.setattr(queue_module, "_queue", None)
    queue = queue_module.get_generation_queue()
    background = BackgroundTasks()

    await schedule_generation_job(
        background, uuid4(), generation_jobs.JOB_KIND_CLASSROOM
    )

    assert background.tasks == []
    assert queue._wakeup.is_set()


async def test_schedule_falls_back_to_background_tasks(monkeypatch: Any) -> None:
    monkeypatch.setattr(settings, "generation_queue_enabled", False)
    background = BackgroundTasks()

    await schedule_generation_job(
        background, uuid4(), generation_jobs.JOB_KIND_CLASSROOM
    )

    assert len(background.tasks) == 1
    assert background.tasks[0].func is queue_module.run_generation_job
