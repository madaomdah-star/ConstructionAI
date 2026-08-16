"""Drawing preview rendering.

Produces reviewable PNG previews of an analysed drawing with the AI's
findings overlaid — detected members in blue, reinforcement callouts in
red — so an engineer can visually verify what the pipeline extracted before
trusting the schedule.

Two rendering paths, one output:

* **PDF** — the page is rasterised with PyMuPDF (true drawing appearance),
  then overlays are painted on top with Pillow.
* **DXF/DWG** — there is no paper rendering, so the page is drawn from the
  parsed vector content itself (lines + text) onto a white canvas, then the
  same overlays are painted.

Files land in ``outputs/<job_id>/preview_page_<n>.png``; the number of pages
rendered is returned so the job record and API can expose them.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.core.storage import Storage
from app.schemas.drawing import PageContent, ParsedDrawing
from app.schemas.geometry import BoundingBox
from app.schemas.reinforcement import DetectedMember, ReinforcementSpec

logger = get_logger(__name__)

# Longest edge of a rendered preview page, in pixels.
_MAX_EDGE_PX = 2200

_MEMBER_COLOR = (29, 111, 216)     # blue
_CALLOUT_COLOR = (216, 35, 29)     # red
_LINE_COLOR = (60, 60, 60)         # DXF vector linework
_TEXT_COLOR = (90, 90, 90)         # DXF vector text
_BACKGROUND = (255, 255, 255)

_PREVIEW_FILENAME = "preview_page_{index:03d}.png"


class PreviewService:
    """Renders per-page preview PNGs with detection overlays."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.storage = Storage(self.settings)

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def generate(
        self,
        job_id: str,
        file_path: Path,
        drawing: ParsedDrawing,
        members: list[DetectedMember],
        specs: list[ReinforcementSpec],
    ) -> int:
        """Render every page of *drawing* and return the page count rendered.

        Never raises for rendering problems — a missing preview must not fail
        an otherwise successful analysis job.
        """
        rendered = 0
        for page in drawing.pages:
            try:
                image, to_px = self._render_base(file_path, page)
                self._draw_overlays(image, to_px, page.index, members, specs)
                destination = self.storage.output_path(
                    job_id, _PREVIEW_FILENAME.format(index=page.index)
                )
                image.save(destination, format="PNG")
                rendered += 1
            except Exception:  # pragma: no cover - defensive; preview is best-effort
                logger.exception("Preview rendering failed for job %s page %d", job_id, page.index)
        logger.info("Rendered %d preview page(s) for job %s", rendered, job_id)
        return rendered

    def preview_path(self, job_id: str, page_index: int) -> Path:
        """Resolve an existing preview PNG (raises NotFoundError if absent)."""
        return self.storage.resolve_output(job_id, _PREVIEW_FILENAME.format(index=page_index))

    # ------------------------------------------------------------------ #
    # Base rendering
    # ------------------------------------------------------------------ #
    def _render_base(self, file_path: Path, page: PageContent):
        """Return (PIL image, drawing-units -> pixels scale factor) for *page*."""
        longest = max(page.width, page.height, 1.0)
        scale = _MAX_EDGE_PX / longest

        if file_path.suffix.lower() == ".pdf":
            image = self._render_pdf_page(file_path, page.index, scale)
            if image is not None:
                return image, scale

        return self._render_vector_page(page, scale), scale

    @staticmethod
    def _render_pdf_page(file_path: Path, page_index: int, scale: float) -> Image.Image | None:
        try:
            import fitz

            with fitz.open(file_path) as document:
                pixmap = document[page_index].get_pixmap(matrix=fitz.Matrix(scale, scale))
                return Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
        except Exception:  # pragma: no cover - fall back to vector rendering
            logger.exception("PDF rasterisation failed for %s page %d", file_path.name, page_index)
            return None

    @staticmethod
    def _render_vector_page(page: PageContent, scale: float) -> Image.Image:
        width = max(int(page.width * scale) + 1, 10)
        height = max(int(page.height * scale) + 1, 10)
        image = Image.new("RGB", (width, height), _BACKGROUND)
        draw = ImageDraw.Draw(image)

        for line in page.lines:
            draw.line(
                (line.start.x * scale, line.start.y * scale, line.end.x * scale, line.end.y * scale),
                fill=_LINE_COLOR,
                width=1,
            )

        font = _font_for(10)
        for span in page.text_spans:
            draw.text((span.bbox.x0 * scale, span.bbox.y0 * scale), span.text, fill=_TEXT_COLOR, font=font)
        return image

    # ------------------------------------------------------------------ #
    # Overlays
    # ------------------------------------------------------------------ #
    @staticmethod
    def _draw_overlays(
        image: Image.Image,
        to_px: float,
        page_index: int,
        members: list[DetectedMember],
        specs: list[ReinforcementSpec],
    ) -> None:
        draw = ImageDraw.Draw(image, "RGBA")
        label_font = _font_for(14)

        for member in members:
            if member.page_index != page_index or member.bbox is None:
                continue
            box = _scaled_box(member.bbox, to_px)
            draw.rectangle(box, outline=_MEMBER_COLOR, width=3, fill=(*_MEMBER_COLOR, 28))
            tag = f"{member.label or member.member_id} [{member.member_type.value}]"
            _draw_label(draw, box[0], box[1], tag, _MEMBER_COLOR, label_font)

        for spec in specs:
            if spec.page_index != page_index or spec.source_bbox is None:
                continue
            box = _scaled_box(spec.source_bbox, to_px)
            draw.rectangle(box, outline=_CALLOUT_COLOR, width=2)
            _draw_label(draw, box[0], box[3], spec.raw_text, _CALLOUT_COLOR, label_font)


def _scaled_box(bbox: BoundingBox, factor: float) -> tuple[float, float, float, float]:
    x0, x1 = sorted((bbox.x0 * factor, bbox.x1 * factor))
    y0, y1 = sorted((bbox.y0 * factor, bbox.y1 * factor))
    return (x0, y0, x1, y1)


def _draw_label(draw: ImageDraw.ImageDraw, x: float, y: float, text: str, color, font) -> None:
    """Draw *text* on a filled tab anchored at (x, y), clamped inside the image."""
    text = text[:48]
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    w, h = right - left, bottom - top
    x = max(0.0, min(x, draw.im.size[0] - w - 6))
    y = max(0.0, min(y, draw.im.size[1] - h - 4))
    draw.rectangle((x, y, x + w + 6, y + h + 4), fill=(*color, 220))
    draw.text((x + 3, y + 2), text, fill=(255, 255, 255), font=font)


def _font_for(size: int):
    try:
        return ImageFont.truetype("arial.ttf", size)
    except OSError:  # pragma: no cover - font availability is host-specific
        return ImageFont.load_default()
