"""Async job state management.

Tracks the lifecycle of an analysis job in memory, with each mutation
persisted to a JSON snapshot under ``cache/jobs/`` so job state survives a
process restart. A single process-wide :class:`JobManager` instance is
shared across requests via :func:`get_job_manager`.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.exceptions import NotFoundError
from app.core.logging import get_logger
from app.schemas.bbs import BarBendingSchedule
from app.schemas.boq import BOQ
from app.schemas.enums import JobStatus
from app.schemas.formwork import FormworkTakeoff
from app.schemas.report import AnalysisReport
from app.schemas.reinforcement import DetectedMember, ReinforcementSpec
from app.schemas.steel_formwork import SteelFormworkTakeoff

logger = get_logger(__name__)


class JobRecord(BaseModel):
    """Full internal state for one analysis job."""

    job_id: str
    filename: str
    status: JobStatus = JobStatus.PENDING
    progress: float = 0.0
    stage: str = ""
    error: str | None = None
    created_at: datetime
    updated_at: datetime
    members: list[DetectedMember] = Field(default_factory=list)
    reinforcement: list[ReinforcementSpec] = Field(default_factory=list)
    bbs: BarBendingSchedule | None = None
    report: AnalysisReport | None = None
    formwork: FormworkTakeoff | None = None
    steel_formwork: SteelFormworkTakeoff | None = None
    boq: BOQ | None = None
    preview_pages: int = 0


class JobManager:
    """Thread/async-safe registry of job state, backed by a JSON snapshot per job."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._jobs: dict[str, JobRecord] = {}
        self._lock = asyncio.Lock()

    @property
    def _jobs_dir(self) -> Path:
        path = self.settings.cache_path / "jobs"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def load_existing(self) -> None:
        """Repopulate in-memory state from previously persisted snapshots (call at startup)."""
        if not self._jobs_dir.is_dir():
            return
        loaded = 0
        for snapshot in self._jobs_dir.glob("*.json"):
            try:
                record = JobRecord.model_validate_json(snapshot.read_text(encoding="utf-8"))
            except Exception as exc:  # pragma: no cover - defensive against corrupt snapshots
                logger.warning("Skipping unreadable job snapshot %s: %s", snapshot, exc)
                continue
            self._jobs[record.job_id] = record
            loaded += 1
        if loaded:
            logger.info("Restored %d job(s) from cache", loaded)

    async def create(self, job_id: str, filename: str) -> JobRecord:
        now = datetime.now(timezone.utc)
        record = JobRecord(job_id=job_id, filename=filename, created_at=now, updated_at=now, stage="uploaded")
        async with self._lock:
            self._jobs[job_id] = record
            self._persist(record)
        return record

    async def get(self, job_id: str) -> JobRecord:
        async with self._lock:
            record = self._jobs.get(job_id)
        if record is None:
            raise NotFoundError(f"Job '{job_id}' not found")
        return record

    async def update(self, job_id: str, **fields: object) -> JobRecord:
        async with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                raise NotFoundError(f"Job '{job_id}' not found")
            updated = record.model_copy(update={**fields, "updated_at": datetime.now(timezone.utc)})
            self._jobs[job_id] = updated
            self._persist(updated)
        return updated

    def _persist(self, record: JobRecord) -> None:
        snapshot_path = self._jobs_dir / f"{record.job_id}.json"
        snapshot_path.write_text(record.model_dump_json(), encoding="utf-8")


_job_manager: JobManager | None = None


def get_job_manager() -> JobManager:
    """Return the process-wide :class:`JobManager` singleton."""
    global _job_manager
    if _job_manager is None:
        _job_manager = JobManager()
        _job_manager.load_existing()
    return _job_manager
