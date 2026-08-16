"""Composite report container aggregating all job outputs."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.schemas.boq import BOQ
from app.schemas.bbs import BarBendingSchedule
from app.schemas.formwork import FormworkTakeoff
from app.schemas.report import AnalysisReport
from app.schemas.steel_formwork import SteelFormworkTakeoff


class JobReportBundle(BaseModel):
    """Aggregate of every produced report for one job.

    Required by the Unified Reports endpoint so a frontend can fetch all
    engineering outputs in a single round-trip.
    """

    job_id: str
    bbs: BarBendingSchedule | None = None
    takeoff: AnalysisReport | None = None
    formwork: FormworkTakeoff | None = None
    steel_formwork: SteelFormworkTakeoff | None = None
    boq: BOQ | None = None
    sections: list[str] = Field(default_factory=list, description="Names of populated sections.")
