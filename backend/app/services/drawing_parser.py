"""Format-dispatching drawing parser.

Routes an uploaded drawing to the right parser by file extension — PDF via
:class:`PDFParser` (PyMuPDF), DXF/DWG via :class:`DXFParser` (ezdxf) — and
returns the same normalised :class:`ParsedDrawing` either way, so the rest
of the pipeline is format-agnostic.
"""

from __future__ import annotations

from pathlib import Path

from app.core.config import Settings, get_settings
from app.core.exceptions import DrawingParsingError
from app.schemas.drawing import ParsedDrawing
from app.services.dxf_parser import DXFParser
from app.services.pdf_parser import PDFParser

_CAD_SUFFIXES = {".dxf", ".dwg"}


class DrawingParser:
    """Parses any supported drawing format into a :class:`ParsedDrawing`."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.pdf_parser = PDFParser(self.settings)
        self.dxf_parser = DXFParser(self.settings)

    def parse(self, file_path: Path, *, force_ocr: bool = False) -> ParsedDrawing:
        suffix = file_path.suffix.lower()
        if suffix == ".pdf":
            return self.pdf_parser.parse(file_path, force_ocr=force_ocr)
        if suffix in _CAD_SUFFIXES:
            return self.dxf_parser.parse(file_path, force_ocr=force_ocr)
        raise DrawingParsingError(
            f"Unsupported drawing format '{suffix}'. Supported: .pdf, .dxf, .dwg"
        )
