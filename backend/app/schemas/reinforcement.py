"""Schemas for detected members and extracted reinforcement."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.schemas.enums import BendShape, MemberType, SteelGrade
from app.schemas.geometry import BoundingBox


class DetectedMember(BaseModel):
    """A structural member identified on the drawing."""

    member_id: str
    member_type: MemberType = MemberType.UNKNOWN
    label: str | None = Field(default=None, description="Drawing tag, e.g. 'B1', 'C2'.")
    bbox: BoundingBox | None = None
    page_index: int = 0
    confidence: float = 0.0


class ReinforcementSpec(BaseModel):
    """A single reinforcement callout parsed from the drawing.

    Represents one bar group, e.g. ``5T16-200`` = 5 bars, grade T (high yield),
    16 mm diameter, at 200 mm spacing.
    """

    raw_text: str
    bar_mark: str | None = None
    member_id: str | None = None
    member_type: MemberType = MemberType.UNKNOWN
    grade: SteelGrade = SteelGrade.UNKNOWN
    diameter_mm: float
    count: int | None = Field(default=None, description="Explicit bar count if given.")
    spacing_mm: float | None = Field(default=None, description="Centre-to-centre spacing if given.")
    bend_shape: BendShape = BendShape.UNKNOWN
    has_hook: bool = False
    is_lap: bool = False
    length_mm: float | None = Field(default=None, description="Bar length if directly dimensioned.")
    page_index: int = 0
    confidence: float = 0.0

    @property
    def is_spacing_based(self) -> bool:
        return self.count is None and self.spacing_mm is not None
