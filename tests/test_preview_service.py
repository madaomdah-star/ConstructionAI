"""Tests for preview rendering."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from app.schemas.drawing import PageContent, ParsedDrawing
from app.schemas.enums import MemberType
from app.schemas.geometry import BoundingBox, Line, Point, TextSpan
from app.schemas.reinforcement import DetectedMember, ReinforcementSpec
from app.services.preview_service import PreviewService

from conftest import build_sample_drawing_pdf


def _vector_drawing() -> ParsedDrawing:
    page = PageContent(
        index=0,
        width=6000,
        height=2000,
        text_spans=[TextSpan(text="B1", bbox=BoundingBox(x0=2900, y0=900, x1=3100, y1=1000))],
        lines=[Line(start=Point(x=0, y=0), end=Point(x=6000, y=0))],
    )
    return ParsedDrawing(source_filename="beam.dxf", page_count=1, pages=[page])


def _member() -> DetectedMember:
    return DetectedMember(
        member_id="M0001",
        member_type=MemberType.BEAM,
        label="B1",
        bbox=BoundingBox(x0=100, y0=700, x1=5900, y1=1300),
        page_index=0,
    )


def _spec() -> ReinforcementSpec:
    return ReinforcementSpec(
        raw_text="5T16-200",
        diameter_mm=16,
        count=5,
        spacing_mm=200,
        page_index=0,
        source_bbox=BoundingBox(x0=2500, y0=300, x1=3000, y1=400),
    )


def test_generate_renders_png_for_pdf(settings_tmp, tmp_path: Path) -> None:
    pdf_path = tmp_path / "drawing.pdf"
    pdf_path.write_bytes(build_sample_drawing_pdf())

    from app.services.pdf_parser import PDFParser

    drawing = PDFParser(settings_tmp).parse(pdf_path)
    service = PreviewService(settings_tmp)

    rendered = service.generate("job-pdf", pdf_path, drawing, [_member()], [_spec()])

    assert rendered == 1
    path = service.preview_path("job-pdf", 0)
    with Image.open(path) as image:
        assert image.size[0] > 100 and image.size[1] > 100


def test_generate_renders_png_for_vector_drawing(settings_tmp, tmp_path: Path) -> None:
    service = PreviewService(settings_tmp)
    fake_dxf = tmp_path / "beam.dxf"
    fake_dxf.write_text("")  # never opened: vector path renders from parsed content

    rendered = service.generate("job-dxf", fake_dxf, _vector_drawing(), [_member()], [_spec()])

    assert rendered == 1
    path = service.preview_path("job-dxf", 0)
    with Image.open(path) as image:
        width, height = image.size
        assert max(width, height) <= 2300  # capped near _MAX_EDGE_PX
        # Overlays must actually paint member-blue and callout-red pixels.
        colors = {pixel for _, pixel in image.convert("RGB").getcolors(maxcolors=100000) or []}
        assert (29, 111, 216) in colors
        assert (216, 35, 29) in colors
