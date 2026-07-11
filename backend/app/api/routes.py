"""API routes: upload, process, status, results, bbs, download."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, UploadFile
from fastapi.responses import FileResponse

from app.api.deps import get_job_manager_dep, get_pipeline_dep, get_settings_dep, get_storage_dep
from app.core.config import Settings
from app.core.exceptions import ConflictError, ValidationError
from app.core.logging import get_logger
from app.core.storage import Storage
from app.schemas.enums import ExportFormat, JobStatus
from app.schemas.job import (
    JobBBSResponse,
    JobResultsResponse,
    JobStatusResponse,
    ProcessRequest,
    ProcessResponse,
    UploadResponse,
)
from app.services.export_service import ExportService
from app.services.job_manager import JobManager
from app.services.pipeline import AnalysisPipeline

logger = get_logger(__name__)

router = APIRouter(tags=["analysis"])

_CONTENT_TYPES = {
    ExportFormat.JSON: "application/json",
    ExportFormat.CSV: "text/csv",
    ExportFormat.EXCEL: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ExportFormat.PDF: "application/pdf",
}
_EXTENSIONS = {
    ExportFormat.JSON: "json",
    ExportFormat.CSV: "csv",
    ExportFormat.EXCEL: "xlsx",
    ExportFormat.PDF: "pdf",
}

_export_service = ExportService()


@router.post("/upload", response_model=UploadResponse)
async def upload_drawing(
    file: UploadFile,
    storage: Storage = Depends(get_storage_dep),
    settings: Settings = Depends(get_settings_dep),
    job_manager: JobManager = Depends(get_job_manager_dep),
) -> UploadResponse:
    """Accept a structural PDF drawing and create a new analysis job."""
    if not file.filename:
        raise ValidationError("No filename provided")

    extension = "." + file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if extension not in settings.allowed_extension_set:
        raise ValidationError(
            f"Unsupported file type '{extension}'. Allowed: {sorted(settings.allowed_extension_set)}"
        )

    job_id = str(uuid.uuid4())
    destination = storage.upload_path(job_id, file.filename)

    size = 0
    max_bytes = settings.max_upload_bytes
    with destination.open("wb") as handle:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > max_bytes:
                handle.close()
                destination.unlink(missing_ok=True)
                raise ValidationError(f"File exceeds maximum upload size of {settings.max_upload_mb}MB")
            handle.write(chunk)

    if size == 0:
        destination.unlink(missing_ok=True)
        raise ValidationError("Uploaded file is empty")

    await job_manager.create(job_id, file.filename)
    logger.info("Uploaded '%s' (%d bytes) as job %s", file.filename, size, job_id)
    return UploadResponse(job_id=job_id, filename=file.filename, size_bytes=size, status=JobStatus.PENDING)


@router.post("/process/{job_id}", response_model=ProcessResponse)
async def process_drawing(
    job_id: str,
    background_tasks: BackgroundTasks,
    request: ProcessRequest | None = None,
    storage: Storage = Depends(get_storage_dep),
    job_manager: JobManager = Depends(get_job_manager_dep),
    pipeline: AnalysisPipeline = Depends(get_pipeline_dep),
) -> ProcessResponse:
    """Trigger asynchronous analysis of a previously uploaded drawing."""
    job = await job_manager.get(job_id)
    if job.status in (JobStatus.PROCESSING, JobStatus.QUEUED):
        raise ConflictError(f"Job '{job_id}' is already {job.status.value}")

    file_path = storage.find_upload(job_id)
    force_ocr = request.force_ocr if request else False

    await job_manager.update(job_id, status=JobStatus.QUEUED, stage="queued", progress=0.0, error=None)
    background_tasks.add_task(pipeline.run, job_id, file_path, job_manager, force_ocr=force_ocr)

    logger.info("Queued job %s for processing (force_ocr=%s)", job_id, force_ocr)
    return ProcessResponse(job_id=job_id, status=JobStatus.QUEUED)


@router.get("/status/{job_id}", response_model=JobStatusResponse)
async def get_status(job_id: str, job_manager: JobManager = Depends(get_job_manager_dep)) -> JobStatusResponse:
    job = await job_manager.get(job_id)
    return JobStatusResponse(
        job_id=job.job_id,
        status=job.status,
        progress=job.progress,
        stage=job.stage,
        error=job.error,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


@router.get("/results/{job_id}", response_model=JobResultsResponse)
async def get_results(job_id: str, job_manager: JobManager = Depends(get_job_manager_dep)) -> JobResultsResponse:
    job = await job_manager.get(job_id)
    return JobResultsResponse(
        job_id=job.job_id,
        status=job.status,
        members=job.members,
        reinforcement=job.reinforcement,
        report=job.report,
    )


@router.get("/bbs/{job_id}", response_model=JobBBSResponse)
async def get_bbs(job_id: str, job_manager: JobManager = Depends(get_job_manager_dep)) -> JobBBSResponse:
    job = await job_manager.get(job_id)
    return JobBBSResponse(job_id=job.job_id, status=job.status, bbs=job.bbs)


@router.get("/download/{job_id}")
async def download_bbs(
    job_id: str,
    format: ExportFormat = ExportFormat.JSON,
    storage: Storage = Depends(get_storage_dep),
    job_manager: JobManager = Depends(get_job_manager_dep),
) -> FileResponse:
    """Export the Bar Bending Schedule for a completed job in the requested format."""
    job = await job_manager.get(job_id)
    if job.status != JobStatus.COMPLETED or job.bbs is None:
        raise ConflictError(f"Job '{job_id}' has no completed BBS to download (status: {job.status.value})")

    filename = f"bbs.{_EXTENSIONS[format]}"
    destination = storage.output_path(job_id, filename)
    _export_service.export(job.bbs, format, destination)

    return FileResponse(
        path=destination,
        media_type=_CONTENT_TYPES[format],
        filename=f"{job_id}_{filename}",
    )
