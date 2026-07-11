"""Shared pytest fixtures: temp settings and a synthetic structural PDF."""

from __future__ import annotations

import sys
from pathlib import Path

import fitz
import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import Settings  # noqa: E402


@pytest.fixture
def settings_tmp(tmp_path: Path) -> Settings:
    """A Settings instance rooted at a fresh temp directory, isolated per test."""
    return Settings(storage_root=str(tmp_path), ocr_enabled=False)


def build_sample_drawing_pdf() -> bytes:
    """Build a small synthetic structural drawing PDF for pipeline tests.

    Contains: a scale annotation (1:100), a beam (B1) with a count-based main
    bar callout and a spacing-based stirrup callout, and a column (C1) with a
    count-based main bar callout and a spacing-based tie callout — enough to
    exercise member detection, reinforcement extraction, geometry scaling,
    and BBS generation end-to-end.
    """
    doc = fitz.open()
    page = doc.new_page(width=600, height=400)

    page.insert_text((450, 30), "SCALE 1:100", fontsize=9)

    # Beam B1
    beam_rect = fitz.Rect(50, 50, 250, 90)
    page.draw_rect(beam_rect, color=(0, 0, 0), width=1)
    page.insert_text((145, 74), "B1", fontsize=10)
    page.insert_text((100, 64), "3T20", fontsize=8)
    page.insert_text((100, 84), "T8-150 LINK", fontsize=8)

    # Column C1
    col_rect = fitz.Rect(350, 50, 390, 90)
    page.draw_rect(col_rect, color=(0, 0, 0), width=1)
    page.insert_text((353, 74), "C1", fontsize=10)
    page.insert_text((352, 64), "4T20", fontsize=8)
    page.insert_text((352, 84), "T8-200 TIE", fontsize=8)

    data = doc.tobytes()
    doc.close()
    return data


@pytest.fixture
def sample_pdf_bytes() -> bytes:
    return build_sample_drawing_pdf()


@pytest.fixture
def sample_pdf_path(tmp_path: Path, sample_pdf_bytes: bytes) -> Path:
    path = tmp_path / "sample_drawing.pdf"
    path.write_bytes(sample_pdf_bytes)
    return path
