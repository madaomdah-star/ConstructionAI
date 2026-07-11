"""Tests for the PDF parsing service."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.exceptions import PDFParsingError
from app.services.pdf_parser import PDFParser


def test_parse_extracts_pages_text_and_lines(sample_pdf_path: Path, settings_tmp) -> None:
    parser = PDFParser(settings_tmp)
    drawing = parser.parse(sample_pdf_path)

    assert drawing.page_count == 1
    assert drawing.source_filename == "sample_drawing.pdf"

    texts = [span.text for span in drawing.all_text_spans]
    assert any("SCALE 1:100" in t for t in texts)
    assert any("B1" == t.strip() for t in texts)
    assert any("3T20" in t for t in texts)

    # Two rectangles were drawn -> 8 line segments total.
    assert len(drawing.all_lines) == 8


def test_scale_detected_from_annotation(sample_pdf_path: Path, settings_tmp) -> None:
    parser = PDFParser(settings_tmp)
    drawing = parser.parse(sample_pdf_path)

    expected_ratio = (25.4 / 72.0) * 100
    assert drawing.scale.detected is True
    assert drawing.scale.label == "1:100"
    assert drawing.scale.ratio == pytest.approx(expected_ratio, rel=1e-6)


def test_scale_falls_back_when_absent(tmp_path: Path, settings_tmp) -> None:
    import fitz

    doc = fitz.open()
    page = doc.new_page(width=200, height=200)
    page.insert_text((10, 10), "NO SCALE HERE", fontsize=8)
    path = tmp_path / "no_scale.pdf"
    doc.save(path)
    doc.close()

    parser = PDFParser(settings_tmp)
    drawing = parser.parse(path)

    assert drawing.scale.detected is False
    assert drawing.scale.confidence == 0.0


def test_parse_missing_file_raises(tmp_path: Path, settings_tmp) -> None:
    parser = PDFParser(settings_tmp)
    with pytest.raises(PDFParsingError):
        parser.parse(tmp_path / "does_not_exist.pdf")
