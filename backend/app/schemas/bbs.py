"""Bar Bending Schedule (BBS) schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field


class BBSItem(BaseModel):
    """A single scheduled bar group — one row of the BBS.

    Field names mirror standard BBS columns so exporters can map 1:1.
    """

    bar_mark: str
    member: str
    member_type: str
    diameter_mm: float
    shape_code: str
    steel_grade: str
    a_mm: float | None = None
    b_mm: float | None = None
    c_mm: float | None = None
    d_mm: float | None = None
    e_mm: float | None = None
    cutting_length_mm: float
    quantity: int
    total_length_m: float = Field(description="quantity * cutting_length in metres.")
    unit_weight_kg_per_m: float
    total_weight_kg: float
    remarks: str | None = None


class BarBendingSchedule(BaseModel):
    """The complete schedule for a drawing/job."""

    job_id: str
    items: list[BBSItem] = Field(default_factory=list)

    @property
    def total_weight_kg(self) -> float:
        return round(sum(item.total_weight_kg for item in self.items), 3)

    @property
    def total_length_m(self) -> float:
        return round(sum(item.total_length_m for item in self.items), 3)

    @property
    def bar_count(self) -> int:
        return sum(item.quantity for item in self.items)

    def weight_by_diameter(self) -> dict[str, float]:
        """Total weight (kg) grouped by bar diameter — key is e.g. 'T16'."""
        grouped: dict[str, float] = {}
        for item in self.items:
            key = f"{item.steel_grade}{int(item.diameter_mm)}"
            grouped[key] = round(grouped.get(key, 0.0) + item.total_weight_kg, 3)
        return grouped
