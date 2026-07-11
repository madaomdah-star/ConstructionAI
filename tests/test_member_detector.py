"""Tests for structural member detection."""

from __future__ import annotations

from pathlib import Path

from app.schemas.drawing import PageContent, ParsedDrawing
from app.schemas.enums import MemberType
from app.schemas.geometry import BoundingBox, Line, Point, TextSpan
from app.services.member_detector import MemberDetector
from app.services.pdf_parser import PDFParser


def _rectangle_lines(x0: float, y0: float, x1: float, y1: float) -> list[Line]:
    corners = [Point(x=x0, y=y0), Point(x=x1, y=y0), Point(x=x1, y=y1), Point(x=x0, y=y1), Point(x=x0, y=y0)]
    return [Line(start=a, end=b) for a, b in zip(corners, corners[1:])]


def test_detects_labelled_member_with_rectangle() -> None:
    lines = _rectangle_lines(50, 50, 250, 90)
    label = TextSpan(text="B1", bbox=BoundingBox(x0=140, y0=65, x1=150, y1=75))
    page = PageContent(index=0, width=600, height=400, text_spans=[label], lines=lines)
    drawing = ParsedDrawing(source_filename="x.pdf", page_count=1, pages=[page])

    members = MemberDetector().detect(drawing)

    assert len(members) == 1
    member = members[0]
    assert member.member_type == MemberType.BEAM
    assert member.label == "B1"
    assert member.bbox is not None
    assert member.bbox.x0 == 50 and member.bbox.x1 == 250
    assert member.confidence == 0.9


def test_label_without_nearby_rectangle_has_no_bbox() -> None:
    label = TextSpan(text="C4", bbox=BoundingBox(x0=10, y0=10, x1=20, y1=20))
    page = PageContent(index=0, width=600, height=400, text_spans=[label], lines=[])
    drawing = ParsedDrawing(source_filename="x.pdf", page_count=1, pages=[page])

    members = MemberDetector().detect(drawing)

    assert len(members) == 1
    assert members[0].member_type == MemberType.COLUMN
    assert members[0].bbox is None
    assert members[0].confidence == 0.5


def test_bar_callout_text_is_not_mistaken_for_member_label() -> None:
    span = TextSpan(text="5T16-200", bbox=BoundingBox(x0=0, y0=0, x1=40, y1=10))
    page = PageContent(index=0, width=600, height=400, text_spans=[span], lines=[])
    drawing = ParsedDrawing(source_filename="x.pdf", page_count=1, pages=[page])

    members = MemberDetector().detect(drawing)

    assert members == []


def test_end_to_end_from_sample_pdf(sample_pdf_path: Path, settings_tmp) -> None:
    drawing = PDFParser(settings_tmp).parse(sample_pdf_path)
    members = MemberDetector().detect(drawing)

    types = {m.member_type for m in members}
    assert MemberType.BEAM in types
    assert MemberType.COLUMN in types
    assert all(m.bbox is not None for m in members)
