"""PDF parsing — the entry point of the AI engine.

Extracts text (with layout position), vector line geometry, and title-block
metadata from a structural PDF using PyMuPDF.  When a page carries little or
no extractable text (a scanned drawing), it falls back to OCR if enabled.

This module never guesses engineering meaning — it only normalises the raw
PDF content into :class:`ParsedDrawing`.  Interpretation (members, bars,
scale-adjusted geometry) happens in downstream services.
"""

from __future__ import annotations

import re
from pathlib import Path

import fitz  # PyMuPDF

from app.core.config import Settings, get_settings
from app.core.exceptions import PDFParsingError
from app.core.logging import get_logger
from app.schemas.drawing import PageContent, ParsedDrawing, ScaleInfo
from app.schemas.geometry import BoundingBox, Line, Point, TextSpan
from app.services.ocr_engine import OCREngine

logger = get_logger(__name__)

# Matches drawing scale annotations such as "1:100", "SCALE 1 : 50", "Scale: 1/20".
_SCALE_PATTERN = re.compile(r"\b(?:SCALE\s*[:=]?\s*)?1\s*[:/]\s*(\d{1,4})\b", re.IGNORECASE)

# Minimum characters of vector text on a page before we consider it "text rich"
# and skip OCR.
_MIN_TEXT_CHARS_FOR_NO_OCR = 40

_TITLE_BLOCK_FIELDS = {
    "drawing no": "drawing_no",
    "drawing number": "drawing_no",
    "project": "project",
    "scale": "scale",
    "title": "title",
    "revision": "revision",
    "rev": "revision",
    "date": "date",
    "drawn by": "drawn_by",
    "checked by": "checked_by",
}


class PDFParser:
    """Parses a structural PDF drawing into a normalised :class:`ParsedDrawing`."""

    def __init__(self, settings: Settings | None = None, ocr_engine: OCREngine | None = None) -> None:
        self.settings = settings or get_settings()
        self.ocr_engine = ocr_engine or OCREngine(self.settings)

    def parse(self, file_path: Path, *, force_ocr: bool = False) -> ParsedDrawing:
        """Parse *file_path* and return the normalised drawing content."""
        if not file_path.is_file():
            raise PDFParsingError(f"File not found: {file_path}")

        try:
            document = fitz.open(file_path)
        except Exception as exc:  # pragma: no cover - fitz raises various backend errors
            raise PDFParsingError(f"Could not open PDF: {exc}") from exc

        if document.page_count == 0:
            document.close()
            raise PDFParsingError("PDF contains no pages")

        pages: list[PageContent] = []
        try:
            for index in range(document.page_count):
                pages.append(self._parse_page(document, index, force_ocr=force_ocr))
        finally:
            document.close()

        drawing = ParsedDrawing(
            source_filename=file_path.name,
            page_count=len(pages),
            pages=pages,
        )
        drawing.scale = self._detect_scale(drawing)
        drawing.title_block = self.extract_title_block(drawing)
        logger.info(
            "Parsed '%s': %d page(s), %d text span(s), %d line(s), scale=%s",
            file_path.name,
            len(pages),
            len(drawing.all_text_spans),
            len(drawing.all_lines),
            drawing.scale.label or "unresolved",
        )
        return drawing

    # ------------------------------------------------------------------ #
    # Per-page extraction
    # ------------------------------------------------------------------ #
    def _parse_page(self, document: "fitz.Document", index: int, *, force_ocr: bool) -> PageContent:
        page = document[index]
        rect = page.rect
        text_spans = self._extract_text_spans(page)
        lines = self._extract_lines(page)

        used_ocr = False
        total_chars = sum(len(span.text) for span in text_spans)
        needs_ocr = force_ocr or total_chars < _MIN_TEXT_CHARS_FOR_NO_OCR
        if needs_ocr and self.ocr_engine.available:
            ocr_spans = self.ocr_engine.extract_text(page)
            if ocr_spans:
                text_spans.extend(ocr_spans)
                used_ocr = True
                logger.debug("Page %d: OCR fallback added %d span(s)", index, len(ocr_spans))
        elif needs_ocr:
            logger.warning(
                "Page %d has sparse text (%d chars) and OCR is unavailable/disabled; "
                "extraction confidence will be reduced.",
                index,
                total_chars,
            )

        return PageContent(
            index=index,
            width=rect.width,
            height=rect.height,
            text_spans=text_spans,
            lines=lines,
            used_ocr=used_ocr,
        )

    @staticmethod
    def _extract_text_spans(page: "fitz.Page") -> list[TextSpan]:
        spans: list[TextSpan] = []
        raw = page.get_text("dict")
        for block in raw.get("blocks", []):
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    text = span.get("text", "").strip()
                    if not text:
                        continue
                    x0, y0, x1, y1 = span["bbox"]
                    spans.append(
                        TextSpan(
                            text=text,
                            bbox=BoundingBox(x0=x0, y0=y0, x1=x1, y1=y1),
                            source="vector",
                            confidence=1.0,
                        )
                    )
        return spans

    @staticmethod
    def _extract_lines(page: "fitz.Page") -> list[Line]:
        lines: list[Line] = []
        try:
            drawings = page.get_drawings()
        except Exception:  # pragma: no cover - defensive against malformed content streams
            return lines

        for drawing in drawings:
            width = float(drawing.get("width") or 0.5)
            for item in drawing.get("items", []):
                op = item[0]
                if op == "l":  # straight line: ("l", p1, p2)
                    p1, p2 = item[1], item[2]
                    lines.append(
                        Line(
                            start=Point(x=p1.x, y=p1.y),
                            end=Point(x=p2.x, y=p2.y),
                            width=width,
                        )
                    )
                elif op == "re":  # rectangle: ("re", Rect)
                    r = item[1]
                    corners = [
                        Point(x=r.x0, y=r.y0),
                        Point(x=r.x1, y=r.y0),
                        Point(x=r.x1, y=r.y1),
                        Point(x=r.x0, y=r.y1),
                        Point(x=r.x0, y=r.y0),
                    ]
                    for a, b in zip(corners, corners[1:]):
                        lines.append(Line(start=a, end=b, width=width))
        return lines

    # ------------------------------------------------------------------ #
    # Scale & title block
    # ------------------------------------------------------------------ #
    def _detect_scale(self, drawing: ParsedDrawing) -> ScaleInfo:
        """Locate a "1:N" style scale annotation and derive a conversion ratio.

        A PDF point is 1/72 inch = 25.4/72 mm on paper.  A drawing authored at
        "1:N" means one paper millimetre represents N real-world millimetres,
        so ``real_mm = point * (25.4/72) * N``.
        """
        for span in drawing.all_text_spans:
            match = _SCALE_PATTERN.search(span.text)
            if match:
                n = float(match.group(1))
                ratio = (25.4 / 72.0) * n
                return ScaleInfo(ratio=ratio, label=f"1:{int(n)}", detected=True, confidence=0.9)

        logger.warning(
            "No scale annotation found in '%s'; falling back to 1:1 paper-mm "
            "(dimensions will be unreliable until a scale is confirmed).",
            drawing.source_filename,
        )
        # Fallback: treat paper points as millimetres directly (ratio derived from pt->mm only).
        return ScaleInfo(ratio=25.4 / 72.0, label=None, detected=False, confidence=0.0)

    @staticmethod
    def extract_title_block(drawing: ParsedDrawing) -> dict[str, str]:
        """Best-effort key/value extraction from a title-block-like region.

        Heuristic: look for known field labels in text spans and take the
        nearest span to the right or immediately below as the value.  Static
        so CAD parsers can reuse it on their own :class:`ParsedDrawing`.
        """
        fields: dict[str, str] = {}
        for page in drawing.pages:
            spans_by_y = sorted(page.text_spans, key=lambda s: (round(s.bbox.y0 / 5), s.bbox.x0))
            for i, span in enumerate(spans_by_y):
                label = span.text.strip().rstrip(":").lower()
                key = _TITLE_BLOCK_FIELDS.get(label)
                if key is None or key in fields:
                    continue
                value = PDFParser._nearest_value(span, spans_by_y[i + 1 : i + 6])
                if value:
                    fields[key] = value
        return fields

    @staticmethod
    def _nearest_value(label_span: TextSpan, candidates: list[TextSpan]) -> str | None:
        best: TextSpan | None = None
        best_dist = float("inf")
        for candidate in candidates:
            same_row = abs(candidate.bbox.y0 - label_span.bbox.y0) < 8
            below = candidate.bbox.y0 > label_span.bbox.y1
            if not (same_row or below):
                continue
            dist = candidate.center.distance_to(label_span.center)
            if dist < best_dist:
                best_dist = dist
                best = candidate
        return best.text.strip() if best else None
