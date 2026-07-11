"""Geometry engine.

Converts drawing-space geometry into real-world millimetres, merges text
fragments split across adjacent PDF spans before extraction, deduplicates
repeated detections, and checks overall geometric consistency.
"""

from __future__ import annotations

from app.core.logging import get_logger
from app.schemas.drawing import PageContent, ScaleInfo
from app.schemas.enums import MemberType, Severity
from app.schemas.geometry import BoundingBox, Line, Point, TextSpan
from app.schemas.reinforcement import DetectedMember, ReinforcementSpec
from app.schemas.report import Finding

logger = get_logger(__name__)

# Two text spans on the same visual line, closer than this gap (drawing units),
# are considered one fragmented label split by a PDF font/style run.
_FRAGMENT_GAP_MAX = 4.0
_FRAGMENT_Y_TOLERANCE = 2.0

# Duplicate members/specs whose positions fall within this radius are merged.
_DUPLICATE_DISTANCE = 3.0


class GeometryEngine:
    """Coordinate conversion, fragment merging, dedup, and consistency checks."""

    # ------------------------------------------------------------------ #
    # 1. Real-world dimension conversion
    # ------------------------------------------------------------------ #
    @staticmethod
    def apply_scale_to_members(members: list[DetectedMember], scale: ScaleInfo) -> list[DetectedMember]:
        """Populate span_length_mm/width_mm/depth_mm on each member from its bbox."""
        updated: list[DetectedMember] = []
        for member in members:
            if member.bbox is None:
                updated.append(member)
                continue
            width_mm = scale.to_mm(member.bbox.width)
            height_mm = scale.to_mm(member.bbox.height)
            # The larger footprint dimension is the member's running span; the
            # smaller is treated as the cross-section width for beams/walls.
            # Columns use height as span (vertical) with both plan dims as section.
            if member.member_type == MemberType.COLUMN:
                span = max(width_mm, height_mm)
                cross = min(width_mm, height_mm)
                width_mm, depth_mm = cross, cross
            else:
                span = max(width_mm, height_mm)
                depth_mm = min(width_mm, height_mm)
                width_mm = depth_mm
            updated.append(
                member.model_copy(
                    update={"span_length_mm": round(span, 1), "width_mm": round(width_mm, 1), "depth_mm": round(depth_mm, 1)}
                )
            )
        return updated

    @staticmethod
    def detect_intersections(lines: list[Line]) -> list[Point]:
        """Return approximate intersection points between line segments (O(n^2), fine for one page)."""
        points: list[Point] = []
        for i, a in enumerate(lines):
            for b in lines[i + 1 :]:
                point = _segment_intersection(a, b)
                if point is not None:
                    points.append(point)
        return points

    # ------------------------------------------------------------------ #
    # 2. Merge fragmented text before extraction
    # ------------------------------------------------------------------ #
    @staticmethod
    def merge_fragmented_text(page: PageContent) -> list[TextSpan]:
        """Merge adjacent same-line text spans into single logical labels.

        PDF generators frequently split one visual string like ``5T16-200``
        into multiple spans at font/style boundaries. Downstream regex
        extraction needs the reassembled string, so spans on the same
        baseline with a small horizontal gap are concatenated in reading
        order.
        """
        spans = sorted(page.text_spans, key=lambda s: (round(s.bbox.y0 / _FRAGMENT_Y_TOLERANCE), s.bbox.x0))
        merged: list[TextSpan] = []
        buffer: list[TextSpan] = []

        def flush() -> None:
            if not buffer:
                return
            if len(buffer) == 1:
                merged.append(buffer[0])
            else:
                text = "".join(s.text for s in buffer)
                x0 = min(s.bbox.x0 for s in buffer)
                y0 = min(s.bbox.y0 for s in buffer)
                x1 = max(s.bbox.x1 for s in buffer)
                y1 = max(s.bbox.y1 for s in buffer)
                confidence = min(s.confidence for s in buffer)
                source = "ocr" if any(s.source == "ocr" for s in buffer) else "vector"
                merged.append(
                    TextSpan(text=text, bbox=BoundingBox(x0=x0, y0=y0, x1=x1, y1=y1), source=source, confidence=confidence)
                )
            buffer.clear()

        for span in spans:
            if buffer:
                prev = buffer[-1]
                same_line = abs(span.bbox.y0 - prev.bbox.y0) <= _FRAGMENT_Y_TOLERANCE
                adjacent = 0 <= (span.bbox.x0 - prev.bbox.x1) <= _FRAGMENT_GAP_MAX
                if same_line and adjacent:
                    buffer.append(span)
                    continue
                flush()
            buffer.append(span)
        flush()

        if len(merged) != len(page.text_spans):
            logger.debug(
                "Page %d: merged %d fragmented span(s) into %d label(s)",
                page.index,
                len(page.text_spans),
                len(merged),
            )
        return merged

    # ------------------------------------------------------------------ #
    # 3. Deduplication
    # ------------------------------------------------------------------ #
    @staticmethod
    def remove_duplicate_members(members: list[DetectedMember]) -> list[DetectedMember]:
        """Drop members with the same label/type/page whose boxes coincide."""
        kept: list[DetectedMember] = []
        for member in members:
            duplicate = False
            for existing in kept:
                if (
                    existing.page_index == member.page_index
                    and existing.member_type == member.member_type
                    and existing.label == member.label
                    and _bbox_close(existing.bbox, member.bbox)
                ):
                    duplicate = True
                    break
            if not duplicate:
                kept.append(member)
        return kept

    @staticmethod
    def remove_duplicate_reinforcement(specs: list[ReinforcementSpec]) -> list[ReinforcementSpec]:
        """Drop reinforcement callouts that are exact repeats at (near) the same position.

        Keeps the highest-confidence copy when duplicates are found — this is
        common when a leader line label is rendered twice (once as the visible
        text, once as a hidden/clipped duplicate) in generated PDFs.
        """
        kept: list[ReinforcementSpec] = []
        for spec in specs:
            duplicate_idx = None
            for idx, existing in enumerate(kept):
                if (
                    existing.page_index == spec.page_index
                    and existing.raw_text == spec.raw_text
                    and existing.member_id == spec.member_id
                    and _bbox_close(existing.source_bbox, spec.source_bbox)
                ):
                    duplicate_idx = idx
                    break
            if duplicate_idx is None:
                kept.append(spec)
            elif spec.confidence > kept[duplicate_idx].confidence:
                kept[duplicate_idx] = spec
        return kept

    # ------------------------------------------------------------------ #
    # 4. Consistency validation
    # ------------------------------------------------------------------ #
    @staticmethod
    def validate_geometry_consistency(members: list[DetectedMember]) -> list[Finding]:
        findings: list[Finding] = []
        for member in members:
            if member.bbox is None:
                findings.append(
                    Finding(
                        severity=Severity.WARNING,
                        code="member_geometry_missing",
                        message=f"Member '{member.label}' has no resolved outline geometry.",
                        member_id=member.member_id,
                    )
                )
                continue
            if member.bbox.width <= 0 or member.bbox.height <= 0:
                findings.append(
                    Finding(
                        severity=Severity.ERROR,
                        code="member_geometry_degenerate",
                        message=f"Member '{member.label}' has a zero-area outline.",
                        member_id=member.member_id,
                    )
                )

        for i, a in enumerate(members):
            if a.bbox is None:
                continue
            for b in members[i + 1 :]:
                if b.bbox is None or a.page_index != b.page_index or a.member_type == b.member_type:
                    continue
                if _bbox_overlap_ratio(a.bbox, b.bbox) > 0.6:
                    findings.append(
                        Finding(
                            severity=Severity.WARNING,
                            code="member_overlap_conflict",
                            message=(
                                f"Members '{a.label}' ({a.member_type}) and '{b.label}' "
                                f"({b.member_type}) overlap substantially — possible misclassification."
                            ),
                            member_id=a.member_id,
                        )
                    )
        return findings


def _bbox_close(a: BoundingBox | None, b: BoundingBox | None) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return (
        abs(a.x0 - b.x0) <= _DUPLICATE_DISTANCE
        and abs(a.y0 - b.y0) <= _DUPLICATE_DISTANCE
        and abs(a.x1 - b.x1) <= _DUPLICATE_DISTANCE
        and abs(a.y1 - b.y1) <= _DUPLICATE_DISTANCE
    )


def _bbox_overlap_ratio(a: BoundingBox, b: BoundingBox) -> float:
    x0 = max(min(a.x0, a.x1), min(b.x0, b.x1))
    y0 = max(min(a.y0, a.y1), min(b.y0, b.y1))
    x1 = min(max(a.x0, a.x1), max(b.x0, b.x1))
    y1 = min(max(a.y0, a.y1), max(b.y0, b.y1))
    if x1 <= x0 or y1 <= y0:
        return 0.0
    intersection = (x1 - x0) * (y1 - y0)
    smaller_area = min(a.width * a.height, b.width * b.height)
    return intersection / smaller_area if smaller_area > 0 else 0.0


def _segment_intersection(a: Line, b: Line) -> Point | None:
    x1, y1, x2, y2 = a.start.x, a.start.y, a.end.x, a.end.y
    x3, y3, x4, y4 = b.start.x, b.start.y, b.end.x, b.end.y
    denom = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(denom) < 1e-9:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / denom
    u = ((x1 - x3) * (y1 - y2) - (y1 - y3) * (x1 - x2)) / denom
    if not (0.0 <= t <= 1.0 and 0.0 <= u <= 1.0):
        return None
    return Point(x=x1 + t * (x2 - x1), y=y1 + t * (y2 - y1))
