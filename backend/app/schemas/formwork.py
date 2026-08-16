"""Formwork design and quantity takeoff schemas.

Two subsystems share these schemas:
- Wood formwork: plywood/timber/props layout & design checks.
- Steel formwork: walers / soldiers / tie rods / wing nuts / scaffolding
  (cuplock / ringlock / frame) used for walls, columns, beams and slabs.

All members are derived from :class:`DetectedMember` (real-world mm), so the
engines stay decoupled from the PDF/DWG extraction layer.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.schemas.enums import MemberType


class FormworkSurface(BaseModel):
    """One form contact area on a member (a 'form face').

    Real-world mm; conversions to m2 are centralised in the engine.
    """

    member_id: str
    member_type: MemberType
    face: str = Field(description="e.g. 'side_a', 'side_b', 'soffit', 'top_of_slab_edge'.")
    width_mm: float
    height_mm: float
    area_m2: float
    count: int = Field(default=1, description="Identical faces in this member (e.g. two beam sides).")


class FormworkMemberTakeoff(BaseModel):
    """Per-member formwork material takeoff (wood + steel combined)."""

    member_id: str
    member_label: str | None = None
    member_type: MemberType
    concrete_volume_m3: float | None = None
    contact_area_m2: float
    surfaces: list[FormworkSurface] = Field(default_factory=list)
    plywood_sheets: float | None = Field(default=None, description="Standard 1220x2440 mm sheets.")
    timber_h20_lm: float | None = Field(default=None, description="H20 beam linear metres.")
    props_count: int | None = None
    steel_waler_lm: float | None = Field(default=None, description="Steel waler linear metres (steel formwork).")
    steel_soldier_lm: float | None = None
    tie_rod_lm_per_member: float | None = None
    tie_rods_count: int | None = None
    wing_nuts_count: int | None = None
    design_checks: list["DesignCheck"] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class DesignCheck(BaseModel):
    """A single design verification result (load / spacing / deflection)."""

    code: str
    description: str
    passed: bool
    demand: float | None = None
    capacity: float | None = None
    unit: str | None = None
    message: str | None = None


class FormworkTakeoff(BaseModel):
    """Aggregate material takeoff for the whole job."""

    job_id: str
    members: list[FormworkMemberTakeoff] = Field(default_factory=list)
    totals: "FormworkTotals"


class FormworkTotals(BaseModel):
    """Aggregate quantities across all members."""

    contact_area_m2: float = 0.0
    concrete_volume_m3: float = 0.0
    plywood_sheets: float = 0.0
    timber_h20_lm: float = 0.0
    props_count: int = 0
    steel_waler_lm: float = 0.0
    steel_soldier_lm: float = 0.0
    tie_rods_count: int = 0
    tie_rod_lm_total: float = 0.0
    wing_nuts_count: int = 0
    scaffolding_units: int = 0


# Re-export to satisfy forward refs -------------------------------------------
FormworkMemberTakeoff.model_rebuild()
FormworkTakeoff.model_rebuild()
