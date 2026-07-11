"""Report schemas: quantity takeoff, summaries, warnings, confidence."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.schemas.enums import Severity


class Finding(BaseModel):
    """A single engineering-rule validation finding."""

    severity: Severity
    code: str
    message: str
    member_id: str | None = None
    bar_mark: str | None = None


class ReinforcementSummaryRow(BaseModel):
    """Reinforcement totals grouped by member and diameter."""

    member: str
    member_type: str
    diameter_mm: float
    steel_grade: str
    quantity: int
    total_length_m: float
    total_weight_kg: float


class ConcreteSummaryRow(BaseModel):
    """Concrete volume estimate for a member (where dimensions are known)."""

    member: str
    member_type: str
    width_mm: float | None = None
    depth_mm: float | None = None
    length_mm: float | None = None
    volume_m3: float | None = None
    note: str | None = None


class QuantityTakeoff(BaseModel):
    """Top-level steel quantity takeoff."""

    total_weight_kg: float
    total_length_m: float
    bar_count: int
    weight_by_diameter_kg: dict[str, float] = Field(default_factory=dict)


class MissingInformation(BaseModel):
    """A gap in the extracted data that limits confidence."""

    subject: str
    description: str
    member_id: str | None = None


class AnalysisReport(BaseModel):
    """The full set of reports generated for a job."""

    job_id: str
    quantity_takeoff: QuantityTakeoff
    reinforcement_summary: list[ReinforcementSummaryRow] = Field(default_factory=list)
    concrete_summary: list[ConcreteSummaryRow] = Field(default_factory=list)
    warnings: list[Finding] = Field(default_factory=list)
    missing_information: list[MissingInformation] = Field(default_factory=list)
    confidence_score: float = Field(ge=0.0, le=1.0, description="Aggregate 0-1 confidence.")
