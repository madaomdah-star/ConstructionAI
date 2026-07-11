"""Analysis pipeline orchestrator.

Wires the full chain — PDF parsing -> member detection -> reinforcement
extraction -> geometry validation -> engineering rules -> BBS generation ->
reporting — updating job progress at each stage. CPU-bound steps run in a
worker thread via :func:`asyncio.to_thread` so the event loop stays
responsive to other requests while a large drawing is processed.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from app.core.config import Settings, get_settings
from app.core.exceptions import ConstructionAIError
from app.core.logging import get_logger
from app.schemas.enums import JobStatus
from app.services.bbs_engine import BBSEngine
from app.services.engineering_rules import EngineeringRulesEngine
from app.services.geometry_engine import GeometryEngine
from app.services.job_manager import JobManager
from app.services.member_detector import MemberDetector
from app.services.pdf_parser import PDFParser
from app.services.reinforcement_extractor import ReinforcementExtractor
from app.services.report_engine import ReportEngine

logger = get_logger(__name__)


class AnalysisPipeline:
    """Runs the full drawing-to-BBS analysis for a single job."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.pdf_parser = PDFParser(self.settings)
        self.member_detector = MemberDetector()
        self.reinforcement_extractor = ReinforcementExtractor()
        self.geometry_engine = GeometryEngine()
        self.rules_engine = EngineeringRulesEngine(self.settings)
        self.bbs_engine = BBSEngine(self.settings)
        self.report_engine = ReportEngine()

    async def run(
        self, job_id: str, file_path: Path, job_manager: JobManager, *, force_ocr: bool = False
    ) -> None:
        """Execute the pipeline for *job_id*, persisting progress as it goes."""
        try:
            await job_manager.update(job_id, status=JobStatus.PROCESSING, stage="parsing", progress=0.05)
            drawing = await _run_blocking(self.pdf_parser.parse, file_path, force_ocr=force_ocr)

            await job_manager.update(job_id, stage="detecting_members", progress=0.25)
            members = await _run_blocking(self.member_detector.detect, drawing)
            members = self.geometry_engine.remove_duplicate_members(members)
            members = self.geometry_engine.apply_scale_to_members(members, drawing.scale)

            await job_manager.update(job_id, stage="extracting_reinforcement", progress=0.45)
            specs = await _run_blocking(self.reinforcement_extractor.extract, drawing, members)

            await job_manager.update(job_id, stage="validating_geometry", progress=0.6)
            geometry_findings = self.geometry_engine.validate_geometry_consistency(members)

            await job_manager.update(job_id, stage="applying_engineering_rules", progress=0.7)
            rule_findings = self.rules_engine.validate(specs, members)

            await job_manager.update(job_id, stage="generating_bbs", progress=0.85)
            schedule, unresolved = self.bbs_engine.generate(job_id, specs, members)

            await job_manager.update(job_id, stage="building_reports", progress=0.95)
            report = self.report_engine.build(
                job_id, schedule, unresolved, members, specs, rule_findings, geometry_findings
            )

            await job_manager.update(
                job_id,
                status=JobStatus.COMPLETED,
                stage="completed",
                progress=1.0,
                error=None,
                members=members,
                reinforcement=specs,
                bbs=schedule,
                report=report,
            )
            logger.info("Job %s completed successfully", job_id)
        except ConstructionAIError as exc:
            logger.warning("Job %s failed: %s", job_id, exc.message)
            await job_manager.update(job_id, status=JobStatus.FAILED, stage="failed", error=exc.message)
        except Exception as exc:  # pragma: no cover - unexpected engine failure
            logger.exception("Job %s failed unexpectedly", job_id)
            await job_manager.update(job_id, status=JobStatus.FAILED, stage="failed", error=str(exc))


async def _run_blocking(func, *args, **kwargs):
    return await asyncio.to_thread(func, *args, **kwargs)
