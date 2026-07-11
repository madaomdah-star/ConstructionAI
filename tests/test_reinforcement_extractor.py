"""Tests for reinforcement callout extraction."""

from __future__ import annotations

from app.schemas.drawing import PageContent, ParsedDrawing
from app.schemas.enums import BendShape, MemberType, SteelGrade
from app.schemas.geometry import BoundingBox, TextSpan
from app.schemas.reinforcement import DetectedMember
from app.services.reinforcement_extractor import ReinforcementExtractor


def _member(bbox: BoundingBox) -> DetectedMember:
    return DetectedMember(member_id="M0001", member_type=MemberType.BEAM, label="B1", bbox=bbox, page_index=0)


def _page(text: str, bbox: BoundingBox) -> PageContent:
    return PageContent(index=0, width=600, height=400, text_spans=[TextSpan(text=text, bbox=bbox)])


def test_count_and_spacing_callout() -> None:
    bbox = BoundingBox(x0=100, y0=60, x1=160, y1=70)
    page = _page("5T16-200", bbox)
    drawing = ParsedDrawing(source_filename="x.pdf", page_count=1, pages=[page])
    member = _member(BoundingBox(x0=50, y0=50, x1=250, y1=90))

    specs = ReinforcementExtractor().extract(drawing, [member])

    assert len(specs) == 1
    spec = specs[0]
    assert spec.grade == SteelGrade.HIGH
    assert spec.diameter_mm == 16
    assert spec.count == 5
    assert spec.spacing_mm == 200
    assert spec.member_id == "M0001"
    assert spec.member_type == MemberType.BEAM


def test_link_keyword_sets_closed_link_shape() -> None:
    bbox = BoundingBox(x0=100, y0=80, x1=170, y1=90)
    page = _page("T8-150 LINK", bbox)
    drawing = ParsedDrawing(source_filename="x.pdf", page_count=1, pages=[page])
    member = _member(BoundingBox(x0=50, y0=50, x1=250, y1=90))

    specs = ReinforcementExtractor().extract(drawing, [member])

    assert specs[0].bend_shape == BendShape.CLOSED_LINK
    assert specs[0].count is None
    assert specs[0].spacing_mm == 150


def test_hook_and_lap_and_length_detected() -> None:
    bbox = BoundingBox(x0=100, y0=60, x1=220, y1=70)
    page = _page("3T20 L=3200 LAP HOOK", bbox)
    drawing = ParsedDrawing(source_filename="x.pdf", page_count=1, pages=[page])

    specs = ReinforcementExtractor().extract(drawing, [])

    spec = specs[0]
    assert spec.length_mm == 3200
    assert spec.is_lap is True
    assert spec.has_hook is True
    assert spec.count == 3


def test_bar_mark_prefix_extracted() -> None:
    bbox = BoundingBox(x0=100, y0=60, x1=220, y1=70)
    page = _page("01: 5T16-200", bbox)
    drawing = ParsedDrawing(source_filename="x.pdf", page_count=1, pages=[page])

    specs = ReinforcementExtractor().extract(drawing, [])

    assert specs[0].bar_mark == "01"


def test_non_callout_text_produces_no_spec() -> None:
    bbox = BoundingBox(x0=0, y0=0, x1=100, y1=10)
    page = _page("SCALE 1:100", bbox)
    drawing = ParsedDrawing(source_filename="x.pdf", page_count=1, pages=[page])

    specs = ReinforcementExtractor().extract(drawing, [])

    assert specs == []


def test_callout_far_from_any_member_is_unlinked() -> None:
    bbox = BoundingBox(x0=1000, y0=1000, x1=1060, y1=1010)
    page = _page("5T16-200", bbox)
    drawing = ParsedDrawing(source_filename="x.pdf", page_count=1, pages=[page])
    member = _member(BoundingBox(x0=50, y0=50, x1=250, y1=90))

    specs = ReinforcementExtractor().extract(drawing, [member])

    assert specs[0].member_id is None
    assert specs[0].member_type == MemberType.UNKNOWN
