"""API routes: upload, process, status, results, bbs, download."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, UploadFile
from fastapi.responses import FileResponse, HTMLResponse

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
from app.schemas.report_bundle import JobReportBundle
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
        preview_pages=job.preview_pages,
    )


@router.get("/bbs/{job_id}", response_model=JobBBSResponse)
async def get_bbs(job_id: str, job_manager: JobManager = Depends(get_job_manager_dep)) -> JobBBSResponse:
    job = await job_manager.get(job_id)
    return JobBBSResponse(job_id=job.job_id, status=job.status, bbs=job.bbs)


@router.get("/preview/{job_id}", response_class=HTMLResponse)
async def preview_page(job_id: str, job_manager: JobManager = Depends(get_job_manager_dep)) -> HTMLResponse:
    """Interactive HTML preview: rendered pages with detection overlays + result tables."""
    job = await job_manager.get(job_id)
    if job.preview_pages <= 0:
        raise ConflictError(
            f"Job '{job_id}' has no rendered preview (status: {job.status.value}). "
            "Process the drawing first."
        )
    return HTMLResponse(_build_preview_html(job))


@router.get("/preview/{job_id}/page/{page_index}")
async def preview_image(
    job_id: str,
    page_index: int,
    settings: Settings = Depends(get_settings_dep),
) -> FileResponse:
    """One rendered preview page (PNG with member/callout overlays)."""
    from app.services.preview_service import PreviewService

    path = PreviewService(settings).preview_path(job_id, page_index)
    return FileResponse(path=path, media_type="image/png")


def _build_preview_html(job) -> str:
    """Self-contained review page for a completed job (no frontend build needed)."""
    import html as _html

    def esc(value: object) -> str:
        return _html.escape(str(value if value is not None else "—"))

    pages = "\n".join(
        f'<figure><img src="/api/preview/{esc(job.job_id)}/page/{i}" alt="page {i}">'
        f"<figcaption>Page {i + 1}</figcaption></figure>"
        for i in range(job.preview_pages)
    )
    member_rows = "\n".join(
        f"<tr><td>{esc(m.label)}</td><td>{esc(m.member_type.value)}</td>"
        f"<td>{esc(m.span_length_mm)}</td><td>{esc(m.width_mm)}</td>"
        f"<td>{esc(m.depth_mm)}</td><td>{m.confidence:.2f}</td></tr>"
        for m in job.members
    )
    spec_rows = "\n".join(
        f"<tr><td>{esc(s.raw_text)}</td><td>{esc(s.count)}</td><td>{s.diameter_mm:g}</td>"
        f"<td>{esc(s.spacing_mm)}</td><td>{esc(s.grade.value)}</td>"
        f"<td>{esc(s.bend_shape.value)}</td><td>{s.confidence:.2f}</td></tr>"
        for s in job.reinforcement
    )
    total_weight = (
        f"{sum(item.total_weight_kg for item in job.bbs.items):,.1f} kg"
        if job.bbs and job.bbs.items
        else "—"
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Preview — {esc(job.filename)}</title>
<style>
  body {{ font-family: system-ui, sans-serif; margin: 0; background: #f4f5f7; color: #1c2733; }}
  header {{ background: #14273e; color: #fff; padding: 14px 24px; }}
  header h1 {{ font-size: 18px; margin: 0 0 4px; }}
  header p {{ margin: 0; font-size: 13px; opacity: .8; }}
  main {{ padding: 20px 24px; max-width: 1400px; margin: 0 auto; }}
  .legend span {{ display: inline-block; margin-right: 18px; font-size: 13px; }}
  .swatch {{ display: inline-block; width: 12px; height: 12px; border-radius: 3px; margin-right: 6px; vertical-align: -1px; }}
  figure {{ margin: 18px 0; background: #fff; border: 1px solid #d8dde3; border-radius: 8px; padding: 10px; }}
  figure img {{ max-width: 100%; height: auto; display: block; }}
  figcaption {{ font-size: 12px; color: #667; padding-top: 6px; }}
  h2 {{ font-size: 15px; margin: 26px 0 8px; }}
  table {{ border-collapse: collapse; width: 100%; background: #fff; font-size: 13px; }}
  th, td {{ border: 1px solid #d8dde3; padding: 5px 9px; text-align: left; }}
  th {{ background: #e9edf2; }}
  .stats {{ display: flex; gap: 14px; margin: 16px 0; flex-wrap: wrap; }}
  .stat {{ background: #fff; border: 1px solid #d8dde3; border-radius: 8px; padding: 10px 16px; }}
  .stat b {{ display: block; font-size: 20px; }}
  .stat small {{ color: #667; }}
</style>
</head>
<body>
<header>
  <h1>ConstructionAI — Drawing Preview</h1>
  <p>{esc(job.filename)} &middot; job {esc(job.job_id)} &middot; status: {esc(job.status.value)}</p>
</header>
<main>
  <div class="stats">
    <div class="stat"><b>{len(job.members)}</b><small>members detected</small></div>
    <div class="stat"><b>{len(job.reinforcement)}</b><small>reinforcement callouts</small></div>
    <div class="stat"><b>{len(job.bbs.items) if job.bbs else 0}</b><small>BBS items</small></div>
    <div class="stat"><b>{total_weight}</b><small>total steel weight</small></div>
  </div>
  <div class="legend">
    <span><i class="swatch" style="background:#1d6fd8"></i>Detected member</span>
    <span><i class="swatch" style="background:#d8231d"></i>Reinforcement callout</span>
  </div>
  {pages}
  <h2>Detected members</h2>
  <table><tr><th>Label</th><th>Type</th><th>Span (mm)</th><th>Width (mm)</th><th>Depth (mm)</th><th>Conf.</th></tr>
  {member_rows or '<tr><td colspan="6">none</td></tr>'}</table>
  <h2>Reinforcement callouts</h2>
  <table><tr><th>Callout</th><th>Count</th><th>Ø (mm)</th><th>Spacing (mm)</th><th>Grade</th><th>Shape</th><th>Conf.</th></tr>
  {spec_rows or '<tr><td colspan="7">none</td></tr>'}</table>
</main>
</body>
</html>"""


@router.get("/formwork/{job_id}")
async def get_formwork(job_id: str, job_manager: JobManager = Depends(get_job_manager_dep)):
    """Wood + steel formwork takeoff and design results for a job."""
    job = await job_manager.get(job_id)
    return {"job_id": job.job_id, "status": job.status,
            "wood": job.formwork, "steel": job.steel_formwork}


@router.get("/boq/{job_id}")
async def get_boq(job_id: str, job_manager: JobManager = Depends(get_job_manager_dep)):
    """Priced bill of quantities for a job."""
    job = await job_manager.get(job_id)
    return {"job_id": job.job_id, "status": job.status, "boq": job.boq}


@router.get("/reports/{job_id}", response_model=JobReportBundle)
async def get_report_bundle(
    job_id: str, job_manager: JobManager = Depends(get_job_manager_dep)
) -> JobReportBundle:
    """All engineering outputs for a job in a single response."""
    job = await job_manager.get(job_id)
    sections = [name for name, val in (
        ("bbs", job.bbs), ("takeoff", job.report), ("formwork", job.formwork),
        ("steel_formwork", job.steel_formwork), ("boq", job.boq)) if val is not None]
    return JobReportBundle(
        job_id=job.job_id, bbs=job.bbs, takeoff=job.report,
        formwork=job.formwork, steel_formwork=job.steel_formwork,
        boq=job.boq, sections=sections,
    )


@router.get("/3d/{job_id}", response_class=HTMLResponse)
async def get_3d(
    job_id: str,
    subject: str = "combined",
    job_manager: JobManager = Depends(get_job_manager_dep),
    settings: Settings = Depends(get_settings_dep),
) -> HTMLResponse:
    """Interactive isometric 3D drawing (rebar | formwork | combined)."""
    from app.drawings.engine import DrawingsEngine

    job = await job_manager.get(job_id)
    if job.status != JobStatus.COMPLETED:
        raise ConflictError(f"Job '{job_id}' not completed (status: {job.status.value})")
    if subject not in ("rebar", "formwork", "combined"):
        raise ValidationError("subject must be one of: rebar, formwork, combined")
    export = DrawingsEngine(settings).generate(job_id, subject, job.members, job.bbs)
    from pathlib import Path

    return HTMLResponse(Path(export.html_path).read_text(encoding="utf-8"))


@router.get("/3d/{job_id}/gltf")
async def get_3d_gltf(
    job_id: str,
    subject: str = "combined",
    job_manager: JobManager = Depends(get_job_manager_dep),
    settings: Settings = Depends(get_settings_dep),
) -> FileResponse:
    """glTF 2.0 model of the job (rebar | formwork | combined)."""
    from app.drawings.engine import DrawingsEngine

    job = await job_manager.get(job_id)
    if job.status != JobStatus.COMPLETED:
        raise ConflictError(f"Job '{job_id}' not completed (status: {job.status.value})")
    if subject not in ("rebar", "formwork", "combined"):
        raise ValidationError("subject must be one of: rebar, formwork, combined")
    export = DrawingsEngine(settings).generate(job_id, subject, job.members, job.bbs)
    return FileResponse(path=export.gltf_path, media_type="model/gltf+json",
                        filename=f"{job_id}_3d_{subject}.gltf")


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


_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/download/{job_id}/formwork")
async def download_formwork(
    job_id: str,
    storage: Storage = Depends(get_storage_dep),
    job_manager: JobManager = Depends(get_job_manager_dep),
) -> FileResponse:
    """Download the formwork takeoff (wood + steel) as an Excel workbook."""
    from app.reports.engine import ReportEngine

    job = await job_manager.get(job_id)
    if job.status != JobStatus.COMPLETED or job.formwork is None:
        raise ConflictError(f"Job '{job_id}' has no formwork takeoff (status: {job.status.value})")
    destination = storage.output_path(job_id, "formwork.xlsx")
    ReportEngine().formwork_excel(job.formwork, job.steel_formwork, destination)
    return FileResponse(path=destination, media_type=_XLSX, filename=f"{job_id}_formwork.xlsx")


@router.get("/download/{job_id}/boq")
async def download_boq(
    job_id: str,
    format: ExportFormat = ExportFormat.EXCEL,
    storage: Storage = Depends(get_storage_dep),
    job_manager: JobManager = Depends(get_job_manager_dep),
) -> FileResponse:
    """Download the BOQ as Excel or PDF."""
    from app.reports.engine import ReportEngine

    job = await job_manager.get(job_id)
    if job.status != JobStatus.COMPLETED or job.boq is None:
        raise ConflictError(f"Job '{job_id}' has no BOQ (status: {job.status.value})")
    engine = ReportEngine()
    if format == ExportFormat.PDF:
        destination = storage.output_path(job_id, "boq.pdf")
        engine.boq_pdf(job.boq, destination)
        return FileResponse(path=destination, media_type="application/pdf",
                            filename=f"{job_id}_boq.pdf")
    destination = storage.output_path(job_id, "boq.xlsx")
    engine.boq_excel(job.boq, destination)
    return FileResponse(path=destination, media_type=_XLSX, filename=f"{job_id}_boq.xlsx")


@router.post("/ipc/{job_id}")
async def create_ipc(
    job_id: str,
    payload: dict,
    storage: Storage = Depends(get_storage_dep),
    job_manager: JobManager = Depends(get_job_manager_dep),
) -> FileResponse:
    """Generate an Interim Payment Certificate PDF.

    Body: ``{"certificate_number":1,"period_start":"2026-01-01",
    "period_end":"2026-01-31","executed":{"C-01":10.0},"contractor":"...",
    "retention_percent":5,"advance_recovery_percent":0}``.
    """
    from datetime import date as _date

    from app.boq.ipc_engine import IPCEngine
    from app.reports.engine import ReportEngine

    job = await job_manager.get(job_id)
    if job.status != JobStatus.COMPLETED or job.boq is None:
        raise ConflictError(f"Job '{job_id}' has no BOQ for an IPC (status: {job.status.value})")

    try:
        cert = IPCEngine().generate(
            job.boq,
            certificate_number=int(payload.get("certificate_number", 1)),
            period_start=_date.fromisoformat(payload["period_start"]),
            period_end=_date.fromisoformat(payload["period_end"]),
            executed=payload.get("executed"),
            previous_executed=payload.get("previous_executed"),
            contractor=payload.get("contractor"),
            currency=payload.get("currency", "EGP"),
            retention_percent=float(payload.get("retention_percent", 5.0)),
            advance_recovery_percent=float(payload.get("advance_recovery_percent", 0.0)),
        )
    except (KeyError, ValueError) as exc:
        raise ValidationError(f"Invalid IPC request: {exc}") from exc

    destination = storage.output_path(job_id, f"ipc_{cert.certificate_number}.pdf")
    ReportEngine().ipc_pdf(cert, destination)
    return FileResponse(path=destination, media_type="application/pdf",
                        filename=f"{job_id}_ipc_{cert.certificate_number}.pdf")
