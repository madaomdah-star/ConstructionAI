"""Steel (metal) formwork design schemas.

The steel formwork engine designates the layout of steel walers, soldiers,
tie rods and scaffolding for walls and columns, performs load/spacing design
checks following ACI 347 / EN 12812 simplifications, and produces a rental /
procurement-oriented material list.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.schemas.enums import MemberType
from app.schemas.formwork import DesignCheck


class SteelFormworkComponent(BaseModel):
    """A discrete steel formwork component assigned to a member."""

    kind: str = Field(description="waler | soldier | tie_rod | wing_nut | scaffold_unit | bracket")
    length_mm: float | None = None
    section: str | None = Field(default=None, description="e.g. 'C200', 'H20-equivalent', 'DW15 tie rod'.")
    role: str | None = None
    count: int = 1


class SteelFormworkDesign(BaseModel):
    """Per-member steel formwork design result."""

    member_id: str
    member_label: str | None = None
    member_type: MemberType
    concrete_pressure_kpa: float | None = Field(
        default=None, description="Design lateral concrete pressure (kPa)."
    )
    waler_spacing_mm: float | None = None
    soldier_spacing_mm: float | None = None
    tie_rod_spacing_mm: float | None = None
    components: list[SteelFormworkComponent] = Field(default_factory=list)
    design_checks: list[DesignCheck] = Field(default_factory=list)
    rental_period_days: int | None = None
    notes: list[str] = Field(default_factory=list)


class SteelFormworkTakeoff(BaseModel):
    """Aggregate steel formwork takeoff across all members of a job."""

    job_id: str
    members: list[SteelFormworkDesign] = Field(default_factory=list)
    totals: "SteelFormworkTotals"


class SteelFormworkTotals(BaseModel):
    waler_lm: float = 0.0
    soldier_pairs_count: int = 0
    tie_rods_count: int = 0
    tie_rod_lm: float = 0.0
    wing_nuts_count: int = 0
    scaffolding_units: int = 0
    rental_period_days_max: int = 0


SteelFormworkTakeoff.model_rebuild()
