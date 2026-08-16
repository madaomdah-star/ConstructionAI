"""Job lifecycle and API request/response schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.bbs import BarBendingSchedule
from app.schemas.enums import ExportFormat, JobStatus
from app.schemas.report import AnalysisReport
from app.schemas.reinforcement import DetectedMember, ReinforcementSpec


class UploadResponse(BaseModel):
    """Response returned immediately after a successful upload."""

    job_id: str
    filename: str
    size_bytes: int
    status: JobStatus = JobStatus.PENDING


class ProcessRequest(BaseModel):
    """Optional overrides accepted when triggering processing."""

    force_ocr: bool = Field(default=False, description="Force OCR even if vector text exists.")


class ProcessResponse(BaseModel):
    job_id: str
    status: JobStatus


class JobStatusResponse(BaseModel):
    """Progress snapshot for a job."""

    job_id: str
    status: JobStatus
    progress: float = Field(ge=0.0, le=1.0, default=0.0)
    stage: str = ""
    error: str | None = None
    created_at: datetime
    updated_at: datetime


class JobResultsResponse(BaseModel):
    """Full analysis results for a completed job."""

    job_id: str
    status: JobStatus
    members: list[DetectedMember] = Field(default_factory=list)
    reinforcement: list[ReinforcementSpec] = Field(default_factory=list)
    report: AnalysisReport | None = None
    preview_pages: int = Field(default=0, description="Number of rendered preview pages available.")


class JobBBSResponse(BaseModel):
    """Bar Bending Schedule for a completed job."""

    job_id: str
    status: JobStatus
    bbs: BarBendingSchedule | None = None


class DownloadRequest(BaseModel):
    """Query parameters for the download endpoint."""

    format: ExportFormat = ExportFormat.JSON
