"""DXF / DWG parsing into the normalised :class:`ParsedDrawing` model.

Reads CAD source files with :mod:`ezdxf` and emits the same schema the PDF
parser produces, so the whole downstream pipeline (member detection,
reinforcement extraction, BBS, preview) works identically for CAD input.

Key differences from PDF handled here:

* **Coordinates** — DXF model space is y-up and real-size (one drawing unit
  is one model unit, typically millimetres).  Geometry is shifted to a
  (0, 0) origin and flipped to the y-down convention the rest of the
  pipeline assumes.
* **Scale** — there is no paper scale: the ``$INSUNITS`` header tells us how
  many millimetres one drawing unit represents, giving an exact
  :class:`ScaleInfo` instead of a "1:N" annotation hunt.
* **Text** — TEXT/MTEXT/ATTRIB entities carry AutoCAD control codes
  (``%%c`` = Ø etc.); MTEXT inline formatting is stripped via
  ``plain_text()``.  Downstream callout normalisation understands ``%%c``.
* **DWG** — a binary DWG is converted through the ODA File Converter add-on
  when it is installed; otherwise a clear, actionable error is raised
  (export the drawing as DXF, or install ODA File Converter).
"""

from __future__ import annotations

from pathlib import Path

from app.core.config import Settings, get_settings
from app.core.exceptions import DrawingParsingError
from app.core.logging import get_logger
from app.schemas.drawing import PageContent, ParsedDrawing, ScaleInfo
from app.schemas.geometry import BoundingBox, Line, Point, TextSpan

logger = get_logger(__name__)

try:
    import ezdxf

    _EZDXF_IMPORTED = True
except ImportError:  # pragma: no cover - exercised when optional extra is absent
    _EZDXF_IMPORTED = False

# $INSUNITS -> millimetres per drawing unit.
_INSUNITS_TO_MM: dict[int, float] = {
    1: 25.4,     # inches
    2: 304.8,    # feet
    4: 1.0,      # millimetres
    5: 10.0,     # centimetres
    6: 1000.0,   # metres
    7: 1_000_000.0,  # kilometres
}

_INSUNITS_LABEL: dict[int, str] = {
    1: "in", 2: "ft", 4: "mm", 5: "cm", 6: "m", 7: "km",
}

# How deep nested INSERT blocks are expanded before giving up (guards against
# pathological self-referencing block structures).
_MAX_BLOCK_DEPTH = 6

# Average glyph advance as a fraction of text height, used to approximate a
# text entity's bounding box without font metrics.
_CHAR_ASPECT = 0.7


class DXFParser:
    """Parses a DXF or DWG drawing into a normalised :class:`ParsedDrawing`."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def parse(self, file_path: Path, *, force_ocr: bool = False) -> ParsedDrawing:  # noqa: ARG002
        """Parse *file_path* (``.dxf`` or ``.dwg``) into a :class:`ParsedDrawing`.

        ``force_ocr`` is accepted for signature parity with the PDF parser and
        ignored — CAD files carry native text.
        """
        if not _EZDXF_IMPORTED:
            raise DrawingParsingError(
                "DXF/DWG support requires the 'ezdxf' package (pip install ezdxf)."
            )
        if not file_path.is_file():
            raise DrawingParsingError(f"File not found: {file_path}")

        document = self._open_document(file_path)

        text_spans: list[TextSpan] = []
        lines: list[Line] = []
        msp = document.modelspace()
        for entity in msp:
            self._collect_entity(entity, text_spans, lines, depth=0)

        if not text_spans and not lines:
            raise DrawingParsingError(f"No drawable content found in '{file_path.name}'")

        width, height = self._normalise_coordinates(text_spans, lines)

        page = PageContent(index=0, width=width, height=height, text_spans=text_spans, lines=lines)
        drawing = ParsedDrawing(
            source_filename=file_path.name,
            page_count=1,
            pages=[page],
            scale=self._scale_from_header(document),
        )
        drawing.title_block = self._extract_title_block(text_spans)
        logger.info(
            "Parsed '%s' (DXF): %d text span(s), %d line(s), units=%s",
            file_path.name,
            len(text_spans),
            len(lines),
            drawing.scale.label or "unknown",
        )
        return drawing

    # ------------------------------------------------------------------ #
    # File opening (DXF native, DWG via ODA File Converter)
    # ------------------------------------------------------------------ #
    def _open_document(self, file_path: Path):
        suffix = file_path.suffix.lower()
        if suffix == ".dxf":
            try:
                return ezdxf.readfile(str(file_path))
            except Exception as exc:
                raise DrawingParsingError(f"Could not read DXF file: {exc}") from exc

        if suffix == ".dwg":
            return self._open_dwg(file_path)

        raise DrawingParsingError(f"Unsupported CAD format '{suffix}' (expected .dxf or .dwg)")

    def _open_dwg(self, file_path: Path):
        try:
            from ezdxf.addons import odafc
        except ImportError as exc:  # pragma: no cover - part of ezdxf, defensive only
            raise DrawingParsingError("DWG support requires the ezdxf ODA add-on.") from exc

        if self.settings.oda_file_converter:
            ezdxf.options.set("odafc-addon", "win_exec_path", self.settings.oda_file_converter)

        try:
            return odafc.readfile(str(file_path))
        except odafc.ODAFCNotInstalledError as exc:
            raise DrawingParsingError(
                "Reading binary DWG files requires the free ODA File Converter "
                "(https://www.opendesign.com/guestfiles/oda_file_converter). "
                "Install it (or set ODA_FILE_CONVERTER to its path), or export "
                "the drawing as DXF and upload that instead."
            ) from exc
        except Exception as exc:
            raise DrawingParsingError(f"Could not convert DWG file: {exc}") from exc

    # ------------------------------------------------------------------ #
    # Entity collection
    # ------------------------------------------------------------------ #
    def _collect_entity(
        self, entity, text_spans: list[TextSpan], lines: list[Line], *, depth: int
    ) -> None:
        kind = entity.dxftype()
        layer = getattr(entity.dxf, "layer", None)

        if kind == "TEXT":
            self._add_text(entity.dxf.text, entity.dxf.insert, entity.dxf.height, text_spans)
        elif kind == "MTEXT":
            self._add_text(entity.plain_text(), entity.dxf.insert, entity.dxf.char_height, text_spans)
        elif kind == "ATTRIB":
            self._add_text(entity.dxf.text, entity.dxf.insert, entity.dxf.height, text_spans)
        elif kind == "LINE":
            start, end = entity.dxf.start, entity.dxf.end
            lines.append(
                Line(start=Point(x=start.x, y=start.y), end=Point(x=end.x, y=end.y), layer=layer)
            )
        elif kind == "LWPOLYLINE":
            points = [(p[0], p[1]) for p in entity.get_points()]
            self._add_polyline(points, bool(entity.closed), layer, lines)
        elif kind == "POLYLINE":
            points = [(v.dxf.location.x, v.dxf.location.y) for v in entity.vertices]
            self._add_polyline(points, bool(entity.is_closed), layer, lines)
        elif kind in ("INSERT", "DIMENSION"):
            if depth >= _MAX_BLOCK_DEPTH:
                return
            # Attribute text on the INSERT itself (tags filled per placement).
            if kind == "INSERT":
                for attrib in getattr(entity, "attribs", []):
                    self._collect_entity(attrib, text_spans, lines, depth=depth + 1)
            try:
                children = entity.virtual_entities()
            except Exception:  # pragma: no cover - malformed block references
                return
            for child in children:
                self._collect_entity(child, text_spans, lines, depth=depth + 1)
        # ARC/CIRCLE/ELLIPSE/SPLINE/HATCH etc. carry no member/callout signal
        # the current detectors use; they are intentionally skipped.

    def _add_text(self, raw_text: str, insert, height: float, text_spans: list[TextSpan]) -> None:
        if raw_text is None:
            return
        for line_index, line_text in enumerate(str(raw_text).splitlines()):
            text = line_text.strip()
            if not text:
                continue
            h = float(height or 2.5)
            x0 = float(insert.x)
            # DXF y-up: successive MTEXT lines run downwards from the insert point.
            y_top = float(insert.y) - line_index * h * 1.6
            text_spans.append(
                TextSpan(
                    text=text,
                    bbox=BoundingBox(x0=x0, y0=y_top - h, x1=x0 + len(text) * h * _CHAR_ASPECT, y1=y_top),
                    source="vector",
                    confidence=1.0,
                )
            )

    @staticmethod
    def _add_polyline(
        points: list[tuple[float, float]], closed: bool, layer: str | None, lines: list[Line]
    ) -> None:
        if len(points) < 2:
            return
        sequence = points + [points[0]] if closed else points
        for (x0, y0), (x1, y1) in zip(sequence, sequence[1:]):
            lines.append(Line(start=Point(x=x0, y=y0), end=Point(x=x1, y=y1), layer=layer))

    # ------------------------------------------------------------------ #
    # Coordinate normalisation & scale
    # ------------------------------------------------------------------ #
    @staticmethod
    def _normalise_coordinates(text_spans: list[TextSpan], lines: list[Line]) -> tuple[float, float]:
        """Shift geometry to a (0,0) origin and flip y-up -> y-down in place.

        Returns the resulting (width, height) of the drawing extents.
        """
        xs: list[float] = []
        ys: list[float] = []
        for span in text_spans:
            xs.extend((span.bbox.x0, span.bbox.x1))
            ys.extend((span.bbox.y0, span.bbox.y1))
        for line in lines:
            xs.extend((line.start.x, line.end.x))
            ys.extend((line.start.y, line.end.y))

        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)

        def fx(x: float) -> float:
            return x - min_x

        def fy(y: float) -> float:
            return max_y - y

        for span in text_spans:
            y0, y1 = fy(span.bbox.y1), fy(span.bbox.y0)
            span.bbox.x0, span.bbox.x1 = fx(span.bbox.x0), fx(span.bbox.x1)
            span.bbox.y0, span.bbox.y1 = y0, y1
        for line in lines:
            line.start.x, line.start.y = fx(line.start.x), fy(line.start.y)
            line.end.x, line.end.y = fx(line.end.x), fy(line.end.y)

        return max_x - min_x, max_y - min_y

    @staticmethod
    def _scale_from_header(document) -> ScaleInfo:
        insunits = int(document.header.get("$INSUNITS", 0) or 0)
        ratio = _INSUNITS_TO_MM.get(insunits)
        if ratio is not None:
            label = f"model units: {_INSUNITS_LABEL[insunits]}"
            return ScaleInfo(ratio=ratio, label=label, detected=True, confidence=1.0)
        # Unitless model space: overwhelmingly authored in millimetres for
        # structural work, so assume mm but flag the low confidence.
        logger.warning("DXF $INSUNITS is unitless; assuming model units are millimetres.")
        return ScaleInfo(ratio=1.0, label="model units: assumed mm", detected=False, confidence=0.3)

    # ------------------------------------------------------------------ #
    # Title block (best effort, reuses the PDF parser's label heuristic)
    # ------------------------------------------------------------------ #
    @staticmethod
    def _extract_title_block(text_spans: list[TextSpan]) -> dict[str, str]:
        from app.services.pdf_parser import PDFParser

        page = PageContent(index=0, width=0, height=0, text_spans=text_spans)
        drawing = ParsedDrawing(source_filename="", page_count=1, pages=[page])
        return PDFParser.extract_title_block(drawing)
