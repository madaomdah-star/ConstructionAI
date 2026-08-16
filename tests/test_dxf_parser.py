"""Tests for DXF parsing into ParsedDrawing."""

from __future__ import annotations

from pathlib import Path

import ezdxf
import pytest

from app.core.exceptions import DrawingParsingError
from app.services.drawing_parser import DrawingParser
from app.services.dxf_parser import DXFParser
from app.services.member_detector import MemberDetector
from app.services.reinforcement_extractor import ReinforcementExtractor


def build_sample_dxf(path: Path) -> Path:
    """A minimal structural DXF: beam outline (B1) + bar callouts, mm units."""
    doc = ezdxf.new("R2010", setup=False)
    doc.header["$INSUNITS"] = 4  # millimetres
    msp = doc.modelspace()

    # Beam outline: closed 6000 x 600 rectangle drawn as a polyline.
    msp.add_lwpolyline(
        [(0, 0), (6000, 0), (6000, 600), (0, 600)], close=True, dxfattribs={"layer": "CONC"}
    )
    msp.add_text("B1", dxfattribs={"height": 100, "layer": "TAGS"}).set_placement((2900, 300))
    msp.add_text("5T16-200", dxfattribs={"height": 80, "layer": "REBAR"}).set_placement((2500, 700))
    # AutoCAD diameter control code notation.
    msp.add_text("%%c12@150", dxfattribs={"height": 80, "layer": "REBAR"}).set_placement((2500, 900))

    file_path = path / "beam.dxf"
    doc.saveas(file_path)
    return file_path


def test_parse_dxf_extracts_text_lines_and_units(tmp_path: Path) -> None:
    file_path = build_sample_dxf(tmp_path)

    drawing = DXFParser().parse(file_path)

    assert drawing.page_count == 1
    texts = [s.text for s in drawing.all_text_spans]
    assert "B1" in texts
    assert "5T16-200" in texts
    assert len(drawing.all_lines) >= 4  # beam rectangle edges
    assert drawing.scale.detected is True
    assert drawing.scale.ratio == 1.0  # mm model units


def test_dxf_coordinates_are_y_down_normalised(tmp_path: Path) -> None:
    file_path = build_sample_dxf(tmp_path)

    drawing = DXFParser().parse(file_path)

    page = drawing.pages[0]
    # The callout sits ABOVE the beam in CAD (y-up); after normalisation to
    # y-down it must have a SMALLER y than the beam tag.
    tag = next(s for s in page.text_spans if s.text == "B1")
    callout = next(s for s in page.text_spans if s.text == "5T16-200")
    assert callout.bbox.y0 < tag.bbox.y0
    assert all(line.start.y >= 0 and line.end.y >= 0 for line in page.lines)


def test_dxf_pipeline_detects_member_and_callouts(tmp_path: Path) -> None:
    file_path = build_sample_dxf(tmp_path)
    drawing = DXFParser().parse(file_path)

    members = MemberDetector().detect(drawing)
    specs = ReinforcementExtractor().extract(drawing, members)

    assert any(m.label == "B1" for m in members)
    raw = {s.raw_text for s in specs}
    assert "5T16-200" in raw
    assert any(s.diameter_mm == 12 and s.spacing_mm == 150 for s in specs)  # from %%c12@150
    # Callouts sit within 3 m of the beam -> must be associated to it.
    beam = next(m for m in members if m.label == "B1")
    assert any(s.member_id == beam.member_id for s in specs)


def test_drawing_parser_dispatches_by_extension(tmp_path: Path) -> None:
    file_path = build_sample_dxf(tmp_path)

    drawing = DrawingParser().parse(file_path)

    assert drawing.source_filename == "beam.dxf"


def test_drawing_parser_rejects_unknown_format(tmp_path: Path) -> None:
    stray = tmp_path / "drawing.svg"
    stray.write_text("<svg/>")

    with pytest.raises(DrawingParsingError):
        DrawingParser().parse(stray)


def test_dwg_without_oda_converter_gives_actionable_error(tmp_path: Path) -> None:
    fake_dwg = tmp_path / "drawing.dwg"
    fake_dwg.write_bytes(b"AC1027 not a real dwg")

    with pytest.raises(DrawingParsingError) as excinfo:
        DXFParser().parse(fake_dwg)

    assert "DXF" in str(excinfo.value) or "ODA" in str(excinfo.value)
