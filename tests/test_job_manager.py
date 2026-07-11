"""Tests for the async job manager."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.exceptions import NotFoundError
from app.schemas.enums import JobStatus
from app.services.job_manager import JobManager


async def test_create_and_get_job(settings_tmp) -> None:
    manager = JobManager(settings_tmp)
    record = await manager.create("job1", "drawing.pdf")

    assert record.status == JobStatus.PENDING
    fetched = await manager.get("job1")
    assert fetched.filename == "drawing.pdf"


async def test_get_missing_job_raises(settings_tmp) -> None:
    manager = JobManager(settings_tmp)
    with pytest.raises(NotFoundError):
        await manager.get("does-not-exist")


async def test_update_job_persists_fields(settings_tmp) -> None:
    manager = JobManager(settings_tmp)
    await manager.create("job1", "drawing.pdf")
    updated = await manager.update("job1", status=JobStatus.PROCESSING, progress=0.5, stage="parsing")

    assert updated.status == JobStatus.PROCESSING
    assert updated.progress == 0.5
    assert updated.stage == "parsing"


async def test_update_missing_job_raises(settings_tmp) -> None:
    manager = JobManager(settings_tmp)
    with pytest.raises(NotFoundError):
        await manager.update("nope", status=JobStatus.PROCESSING)


async def test_snapshot_survives_reload(settings_tmp) -> None:
    manager = JobManager(settings_tmp)
    await manager.create("job1", "drawing.pdf")
    await manager.update("job1", status=JobStatus.COMPLETED, progress=1.0)

    reloaded = JobManager(settings_tmp)
    reloaded.load_existing()
    record = await reloaded.get("job1")

    assert record.status == JobStatus.COMPLETED
    assert record.progress == 1.0


def test_jobs_persisted_to_cache_dir(settings_tmp) -> None:
    jobs_dir: Path = settings_tmp.cache_path / "jobs"
    manager = JobManager(settings_tmp)
    import asyncio

    asyncio.run(manager.create("job1", "drawing.pdf"))

    assert (jobs_dir / "job1.json").is_file()
