"""Geometric primitives used throughout drawing analysis.

Coordinates are expressed in PDF/drawing units unless a field name states
otherwise (``*_mm`` fields are real-world millimetres after scale conversion).
"""

from __future__ import annotations

import math

from pydantic import BaseModel, Field


class Point(BaseModel):
    """A 2D point in drawing space."""

    x: float
    y: float

    def distance_to(self, other: "Point") -> float:
        return math.hypot(self.x - other.x, self.y - other.y)


class Line(BaseModel):
    """A straight segment between two points."""

    start: Point
    end: Point
    layer: str | None = None
    width: float = 0.0

    @property
    def length(self) -> float:
        return self.start.distance_to(self.end)

    @property
    def angle_deg(self) -> float:
        """Orientation in degrees, normalised to [0, 180)."""
        angle = math.degrees(math.atan2(self.end.y - self.start.y, self.end.x - self.start.x))
        return angle % 180.0

    @property
    def is_horizontal(self) -> bool:
        a = self.angle_deg
        return a < 5.0 or a > 175.0

    @property
    def is_vertical(self) -> bool:
        return abs(self.angle_deg - 90.0) < 5.0


class BoundingBox(BaseModel):
    """Axis-aligned bounding box."""

    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return abs(self.x1 - self.x0)

    @property
    def height(self) -> float:
        return abs(self.y1 - self.y0)

    @property
    def center(self) -> Point:
        return Point(x=(self.x0 + self.x1) / 2.0, y=(self.y0 + self.y1) / 2.0)

    def contains(self, point: Point) -> bool:
        return (
            min(self.x0, self.x1) <= point.x <= max(self.x0, self.x1)
            and min(self.y0, self.y1) <= point.y <= max(self.y0, self.y1)
        )


class TextSpan(BaseModel):
    """A positioned run of text extracted from a drawing."""

    text: str
    bbox: BoundingBox
    source: str = Field(default="vector", description="'vector' or 'ocr'")
    confidence: float = 1.0

    @property
    def center(self) -> Point:
        return self.bbox.center
