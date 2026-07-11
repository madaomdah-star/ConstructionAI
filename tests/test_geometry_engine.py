"""Tests for the geometry engine."""

from __future__ import annotations

from app.schemas.drawing import PageContent, ScaleInfo
from app.schemas.enums import MemberType, Severity
from app.schemas.geometry import BoundingBox, Line, Point, TextSpan
from app.schemas.reinforcement import DetectedMember, ReinforcementSpec
from app.services.geometry_engine import GeometryEngine


def test_apply_scale_to_beam_member() -> None:
    member = DetectedMember(
        member_id="M1",
        member_type=MemberType.BEAM,
        bbox=BoundingBox(x0=0, y0=0, x1=100, y1=20),
    )
    scale = ScaleInfo(ratio=2.0, detected=True)

    [updated] = GeometryEngine.apply_scale_to_members([member], scale)

    assert updated.span_length_mm == 200.0
    assert updated.width_mm == 40.0
    assert updated.depth_mm == 40.0


def test_apply_scale_to_column_member() -> None:
    member = DetectedMember(
        member_id="M1",
        member_type=MemberType.COLUMN,
        bbox=BoundingBox(x0=0, y0=0, x1=30, y1=60),
    )
    scale = ScaleInfo(ratio=1.0, detected=True)

    [updated] = GeometryEngine.apply_scale_to_members([member], scale)

    assert updated.span_length_mm == 60.0
    assert updated.width_mm == 30.0
    assert updated.depth_mm == 30.0


def test_member_without_bbox_is_unchanged() -> None:
    member = DetectedMember(member_id="M1", member_type=MemberType.SLAB, bbox=None)
    [updated] = GeometryEngine.apply_scale_to_members([member], ScaleInfo(ratio=1.0))
    assert updated.span_length_mm is None


def test_detect_intersections_finds_crossing_lines() -> None:
    a = Line(start=Point(x=0, y=5), end=Point(x=10, y=5))
    b = Line(start=Point(x=5, y=0), end=Point(x=5, y=10))
    points = GeometryEngine.detect_intersections([a, b])
    assert len(points) == 1
    assert points[0].x == 5 and points[0].y == 5


def test_detect_intersections_ignores_parallel_lines() -> None:
    a = Line(start=Point(x=0, y=0), end=Point(x=10, y=0))
    b = Line(start=Point(x=0, y=5), end=Point(x=10, y=5))
    assert GeometryEngine.detect_intersections([a, b]) == []


def test_merge_fragmented_text_reassembles_split_spans() -> None:
    span1 = TextSpan(text="5T16", bbox=BoundingBox(x0=100, y0=60, x1=130, y1=70))
    span2 = TextSpan(text="-200", bbox=BoundingBox(x0=131, y0=60, x1=150, y1=70))
    page = PageContent(index=0, width=600, height=400, text_spans=[span1, span2])

    merged = GeometryEngine.merge_fragmented_text(page)

    assert len(merged) == 1
    assert merged[0].text == "5T16-200"


def test_merge_fragmented_text_keeps_distant_spans_separate() -> None:
    span1 = TextSpan(text="B1", bbox=BoundingBox(x0=100, y0=60, x1=110, y1=70))
    span2 = TextSpan(text="C1", bbox=BoundingBox(x0=400, y0=60, x1=410, y1=70))
    page = PageContent(index=0, width=600, height=400, text_spans=[span1, span2])

    merged = GeometryEngine.merge_fragmented_text(page)

    assert len(merged) == 2


def test_remove_duplicate_members_collapses_coincident_boxes() -> None:
    bbox = BoundingBox(x0=0, y0=0, x1=100, y1=20)
    m1 = DetectedMember(member_id="M1", member_type=MemberType.BEAM, label="B1", bbox=bbox)
    m2 = DetectedMember(member_id="M2", member_type=MemberType.BEAM, label="B1", bbox=bbox)
    kept = GeometryEngine.remove_duplicate_members([m1, m2])
    assert len(kept) == 1


def test_remove_duplicate_reinforcement_keeps_highest_confidence() -> None:
    bbox = BoundingBox(x0=0, y0=0, x1=10, y1=10)
    low = ReinforcementSpec(raw_text="5T16-200", diameter_mm=16, source_bbox=bbox, confidence=0.4)
    high = ReinforcementSpec(raw_text="5T16-200", diameter_mm=16, source_bbox=bbox, confidence=0.9)
    kept = GeometryEngine.remove_duplicate_reinforcement([low, high])
    assert len(kept) == 1
    assert kept[0].confidence == 0.9


def test_validate_geometry_consistency_flags_missing_and_degenerate() -> None:
    missing = DetectedMember(member_id="M1", member_type=MemberType.BEAM, bbox=None)
    degenerate = DetectedMember(
        member_id="M2", member_type=MemberType.COLUMN, bbox=BoundingBox(x0=5, y0=5, x1=5, y1=20)
    )
    findings = GeometryEngine.validate_geometry_consistency([missing, degenerate])
    codes = {f.code for f in findings}
    assert "member_geometry_missing" in codes
    assert "member_geometry_degenerate" in codes
    assert any(f.severity == Severity.ERROR for f in findings)


def test_validate_geometry_consistency_flags_overlap() -> None:
    beam = DetectedMember(
        member_id="M1", member_type=MemberType.BEAM, label="B1", bbox=BoundingBox(x0=0, y0=0, x1=100, y1=50)
    )
    slab = DetectedMember(
        member_id="M2", member_type=MemberType.SLAB, label="S1", bbox=BoundingBox(x0=10, y0=10, x1=90, y1=40)
    )
    findings = GeometryEngine.validate_geometry_consistency([beam, slab])
    assert any(f.code == "member_overlap_conflict" for f in findings)
