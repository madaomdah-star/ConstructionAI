"""OCR fallback for scanned / rasterised drawing pages.

Vector-text extraction (PyMuPDF) is preferred and always tried first; this
engine only runs when a page has too little extractable text, is forced, or
:attr:`Settings.ocr_enabled` is on. It degrades gracefully: if ``pytesseract``
or the Tesseract binary isn't installed, :attr:`available` is ``False`` and
callers fall back to vector-only extraction with a logged warning rather than
crashing.
"""

from __future__ import annotations

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.schemas.geometry import BoundingBox, TextSpan

logger = get_logger(__name__)

try:
    import pytesseract
    from PIL import Image

    _PYTESSERACT_IMPORTED = True
except ImportError:  # pragma: no cover - exercised when optional extra is absent
    _PYTESSERACT_IMPORTED = False


class OCREngine:
    """Wraps Tesseract OCR for use as a fallback text source."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._checked = False
        self._available = False

    @property
    def available(self) -> bool:
        """Whether OCR can actually run (enabled in config + dependency present)."""
        if not self.settings.ocr_enabled:
            return False
        if not self._checked:
            self._available = self._probe()
            self._checked = True
        return self._available

    def _probe(self) -> bool:
        if not _PYTESSERACT_IMPORTED:
            logger.warning("OCR enabled but 'pytesseract'/'Pillow' is not installed.")
            return False
        if self.settings.tesseract_cmd:
            pytesseract.pytesseract.tesseract_cmd = self.settings.tesseract_cmd
        try:
            pytesseract.get_tesseract_version()
        except Exception as exc:  # pragma: no cover - depends on host installation
            logger.warning("OCR enabled but Tesseract binary is unavailable: %s", exc)
            return False
        return True

    def extract_text(self, page: object, *, zoom: float = 2.0) -> list[TextSpan]:
        """Render *page* (a ``fitz.Page``) to an image and OCR it.

        Returns an empty list if OCR is unavailable rather than raising, so
        callers can treat this purely as a best-effort enrichment step.
        """
        if not self.available:
            return []

        try:
            matrix_scale = zoom
            pixmap = page.get_pixmap(matrix=_zoom_matrix(matrix_scale))
            image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
            data = pytesseract.image_to_data(image, output_type=pytesseract.Output.DICT)
        except Exception as exc:  # pragma: no cover - depends on host installation
            logger.warning("OCR extraction failed: %s", exc)
            return []

        spans: list[TextSpan] = []
        n = len(data.get("text", []))
        for i in range(n):
            text = data["text"][i].strip()
            if not text:
                continue
            conf_raw = data.get("conf", ["-1"] * n)[i]
            try:
                confidence = max(0.0, float(conf_raw) / 100.0)
            except (TypeError, ValueError):
                confidence = 0.0
            x, y, w, h = (
                data["left"][i],
                data["top"][i],
                data["width"][i],
                data["height"][i],
            )
            # Pixmap is rendered at `matrix_scale`x; map back to PDF point space.
            spans.append(
                TextSpan(
                    text=text,
                    bbox=BoundingBox(
                        x0=x / matrix_scale,
                        y0=y / matrix_scale,
                        x1=(x + w) / matrix_scale,
                        y1=(y + h) / matrix_scale,
                    ),
                    source="ocr",
                    confidence=confidence,
                )
            )
        return spans


def _zoom_matrix(scale: float):
    import fitz

    return fitz.Matrix(scale, scale)
