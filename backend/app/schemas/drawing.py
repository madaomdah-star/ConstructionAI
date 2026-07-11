"""Schemas describing a parsed drawing and its scale."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.schemas.geometry import Line, TextSpan


class ScaleInfo(BaseModel):
    """Mapping between drawing units and real-world millimetres."""

    ratio: float = Field(
        default=1.0,
        description="Real-world mm per one drawing unit (point). e.g. 1:100 -> mm/point.",
    )
    label: str | None = Field(default=None, description="Raw scale text, e.g. '1:100'.")
    detected: bool = False
    confidence: float = 0.0

    def to_mm(self, drawing_length: float) -> float:
        """Convert a length in drawing units to real-world millimetres."""
        return drawing_length * self.ratio


class PageContent(BaseModel):
    """Everything extracted from a single PDF page."""

    index: int
    width: float
    height: float
    text_spans: list[TextSpan] = Field(default_factory=list)
    lines: list[Line] = Field(default_factory=list)
    used_ocr: bool = False


class ParsedDrawing(BaseModel):
    """Normalised result of parsing a PDF drawing."""

    source_filename: str
    page_count: int
    pages: list[PageContent] = Field(default_factory=list)
    scale: ScaleInfo = Field(default_factory=ScaleInfo)
    title_block: dict[str, str] = Field(default_factory=dict)

    @property
    def all_text_spans(self) -> list[TextSpan]:
        return [span for page in self.pages for span in page.text_spans]

    @property
    def all_lines(self) -> list[Line]:
        return [line for page in self.pages for line in page.lines]
