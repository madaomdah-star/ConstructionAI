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


def _specs_for(text: str):
    bbox = BoundingBox(x0=100, y0=60, x1=220, y1=70)
    page = _page(text, bbox)
    drawing = ParsedDrawing(source_filename="x.pdf", page_count=1, pages=[page])
    return ReinforcementExtractor().extract(drawing, [])


def test_space_separated_count_and_at_spacing() -> None:
    specs = _specs_for("28 T25")
    assert len(specs) == 1 and specs[0].count == 28 and specs[0].diameter_mm == 25

    specs = _specs_for("6 T10@100")
    assert specs[0].count == 6 and specs[0].spacing_mm == 100


def test_nonbreaking_space_notation() -> None:
    specs = _specs_for("22\xa0T16\xa0@150")
    assert specs[0].count == 22 and specs[0].diameter_mm == 16 and specs[0].spacing_mm == 150


def test_diameter_symbol_variants() -> None:
    for text in ("Ø16@200", "%%c16@200", "ø16@200", "φ16@200"):
        specs = _specs_for(text)
        assert len(specs) == 1, text
        assert specs[0].diameter_mm == 16 and specs[0].spacing_mm == 200


def test_combined_callout_produces_two_specs() -> None:
    specs = _specs_for("2T16+2T20")
    assert len(specs) == 2
    assert {s.diameter_mm for s in specs} == {16, 20}


def test_leading_zero_suffix_is_bar_mark_not_spacing() -> None:
    specs = _specs_for("100T16-068")
    assert specs[0].count == 100
    assert specs[0].spacing_mm is None
    assert specs[0].bar_mark == "068"


def test_each_way_and_top_bottom_flags() -> None:
    specs = _specs_for("T10@200 T&B")
    assert specs[0].top_and_bottom is True

    specs = _specs_for("T12@200 E.W.")
    assert specs[0].each_way is True


def test_nonstandard_diameter_rejected() -> None:
    assert _specs_for("T31") == []
    assert _specs_for("REINFORCEMENT-(PART 01)") == []


def test_plan_note_false_positives_rejected() -> None:
    for text in (
        "FOUNDATION LEVEL  -PLOT  1031",
        "T.O.C.(+21.00 m)",
        "REH-MD01-MDU-ST-OCC-1031-SD-310050",
        "13-06-2026",
        "500 MPA",
        "AREA  - 1RA -08SP)1031-1032-1033(02",
    ):
        assert _specs_for(text) == [], text


def test_callout_far_from_any_member_is_unlinked() -> None:
    bbox = BoundingBox(x0=1000, y0=1000, x1=1060, y1=1010)
    page = _page("5T16-200", bbox)
    drawing = ParsedDrawing(source_filename="x.pdf", page_count=1, pages=[page])
    member = _member(BoundingBox(x0=50, y0=50, x1=250, y1=90))

    specs = ReinforcementExtractor().extract(drawing, [member])

    assert specs[0].member_id is None
    assert specs[0].member_type == MemberType.UNKNOWN
