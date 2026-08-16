"""BOQ (Bill of Quantities) and IPC (Interim Payment Certificate) schemas.

The BOQ aggregates *every* measured category of the project — concrete,
reinforcement, formwork (wood + steel), masonry, finishes, excavation — into
rows with item code, description, unit, quantity and unit rate. The IPC
engine then layers executed quantities, variations and retention to produce
a contractor payment certificate.
"""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field

from app.schemas.enums import MemberType


class BOQRow(BaseModel):
    """One line of the bill of quantities."""

    item_code: str
    description: str
    unit: str = Field(description="m3, m2, kg, ton, No, lm, …")
    quantity: float
    unit_rate: float = 0.0
    amount: float = Field(default=0.0, description="quantity * unit_rate, computed automatically when 0.")
    category: str = Field(description="concrete | reinforcement | formwork | masonry | finishes | etc.")
    member_type: MemberType | None = None
    member_label: str | None = None
    source: str = Field(default="auto", description="auto | manual | imported")


class BOQ(BaseModel):
    """A complete bill of quantities for a job."""

    job_id: str
    rows: list[BOQRow] = Field(default_factory=list)

    @property
    def grand_total(self) -> float:
        return round(sum(r.amount for r in self.rows), 2)


class IPCLine(BaseModel):
    """One executed line within an interim payment certificate."""

    boq_item_code: str
    description: str
    unit: str
    boq_quantity: float
    previous_executed: float = 0.0
    this_executed: float = 0.0
    cumulative_executed: float = 0.0
    unit_rate: float
    this_amount: float = 0.0
    cumulative_amount: float = 0.0


class VariationLine(BaseModel):
    """A priced variation line (out of original BOQ scope)."""

    code: str
    description: str
    unit: str
    quantity: float
    unit_rate: float
    amount: float


class PaymentCertificate(BaseModel):
    """An interim payment certificate (IPC) for a contractor/subcontractor."""

    job_id: str
    certificate_number: int
    period_start: date
    period_end: date
    contractor: str | None = None
    currency: str = "EGP"
    lines: list[IPCLine] = Field(default_factory=list)
    variations: list[VariationLine] = Field(default_factory=list)
    retention_percent: float = Field(default=5.0, ge=0.0, le=100.0)
    advance_recovery_percent: float = 0.0
    prev_certified_amount: float = 0.0

    @property
    def gross_work_done(self) -> float:
        return round(sum(l.this_amount for l in self.lines), 2)

    @property
    def variation_total(self) -> float:
        return round(sum(v.amount for v in self.variations), 2)

    @property
    def total_work_this_period(self) -> float:
        return round(self.gross_work_done + self.variation_total, 2)

    @property
    def retention_amount(self) -> float:
        return round(self.total_work_this_period * self.retention_percent / 100.0, 2)

    @property
    def advance_recovery_amount(self) -> float:
        return round(self.total_work_this_period * self.advance_recovery_percent / 100.0, 2)

    @property
    def net_payable(self) -> float:
        return round(
            self.total_work_this_period - self.retention_amount - self.advance_recovery_amount,
            2,
        )
