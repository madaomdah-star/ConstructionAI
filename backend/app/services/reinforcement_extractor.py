"""Reinforcement callout extraction.

Parses bar-schedule notation out of drawing text — e.g. ``5T16-200``,
``28 T25``, ``6 T10@100``, ``T12@150``, ``Ø16@200``, ``2T16+2T20`` — into
structured :class:`ReinforcementSpec` records, and associates each callout
with the nearest detected member so downstream engines can resolve real
dimensions.

This is text-pattern extraction grounded in reinforcement detailing
convention (grade letter + diameter + optional count/spacing/keywords), not
free-form OCR guessing: every field is only populated when the notation
unambiguously implies it.  Two guards keep plan-note text (dates, plot
numbers, drawing codes) from producing phantom bars:

* the diameter must be a standard rebar size (:data:`STANDARD_DIAMETERS_MM`);
* the grade letter must not sit inside a longer word or number
  (``-PLOT 1031`` or ``REINFORCEMENT-(PART 01)`` never match).
"""

from __future__ import annotations

import re

from app.core.logging import get_logger
from app.schemas.drawing import ParsedDrawing
from app.schemas.enums import BendShape, MemberType, SteelGrade
from app.schemas.geometry import TextSpan
from app.schemas.reinforcement import DetectedMember, ReinforcementSpec
from app.services.geometry_engine import GeometryEngine

logger = get_logger(__name__)

# Commercially rolled deformed/plain bar sizes (mm). A "diameter" outside this
# set is treated as non-reinforcement text (e.g. "PART 01" -> T1 is rejected).
STANDARD_DIAMETERS_MM: frozenset[int] = frozenset(
    {6, 8, 10, 12, 13, 14, 16, 18, 19, 20, 22, 25, 26, 28, 32, 36, 40, 50}
)

# Plausible centre-to-centre spacing range (mm) for bars in members.
_SPACING_MIN_MM = 25
_SPACING_MAX_MM = 1000

# Alternate diameter symbols normalised to "Ø" before matching. "%%c"/"%%C"
# is the AutoCAD control code for the diameter symbol and survives in text
# extracted from DXF/DWG-derived PDFs.
_DIA_SYMBOL_RE = re.compile(r"%%[cC]|[øφΦϕ⌀∅]")

# One bar-group callout:
#   [count] GRADE dia [@|- spacing]
# e.g. "5T16-200", "28 T25", "6 T10@100", "676 T16 @300", "Ø16@200",
#      "T12 @ 150 c/c", "R10-300".
# The look-around guards stop matches inside words/numbers ("PLOT 1031",
# "T.O.C.", drawing numbers).
_CALLOUT_RE = re.compile(
    r"(?<![A-Za-z0-9.])"
    r"(?:(?P<count>\d{1,3})\s*[-xX×]?\s*)?"
    r"(?P<grade>[TRHYD]|Ø)\s?"
    r"(?P<dia>\d{1,2})"
    r"(?!\.?\d)"
    r"(?:\s*(?:@|[-])\s*(?P<spacing>\d{2,4})(?!\.?\d)\s*(?:MM\b|C/C)?)?",
    re.IGNORECASE,
)

# Leading bar-mark token, e.g. "01:", "BM-04 -" before the callout.
_MARK_RE = re.compile(r"^(?P<mark>[A-Za-z0-9]{1,6})\s*[:\-]\s*(?=\d*\s*(?:[TRHYD]|Ø)\s?\d)")

# Explicit length dimensioning, e.g. "L=3200", "L = 3200mm".
_LENGTH_RE = re.compile(r"\bL\s*=\s*(\d{3,6})\b", re.IGNORECASE)

_GRADE_MAP = {
    "T": SteelGrade.HIGH,
    "H": SteelGrade.HIGH,
    "Y": SteelGrade.HIGH,
    "D": SteelGrade.HIGH,
    "R": SteelGrade.MILD,
    "Ø": SteelGrade.UNKNOWN,
}

_LINK_KEYWORDS = ("LINK", "STIRRUP", "STIRR", "TIE")
_U_BEND_KEYWORDS = ("U-BAR", "U BAR", "UBAR")
_L_BEND_KEYWORDS = ("BENT", "L-BAR", "CRANK", "CRANKED")
_HOOK_KEYWORDS = ("HOOK",)
_LAP_KEYWORDS = ("LAP", "LAPPED", "SPLICE")
_EACH_WAY_RE = re.compile(r"\bEACH\s+WAY\b|\bE\.?W\.?\b|\bBOTH\s+WAYS\b|\bB\.?W\.?\b")
_TOP_BOTTOM_RE = re.compile(r"\bT\s*[&+]\s*B\b|\bTOP\s*(?:&|AND)\s*BOT(?:TOM)?\b|\bE\.?F\.?\b|\bEACH\s+FACE\b")

# Fallback callout->member association radius in drawing units, used when the
# drawing scale is unknown (paper points on an unscaled PDF).
_MAX_MEMBER_DISTANCE = 250.0

# When the scale IS known, associate within this real-world radius instead —
# it means the same thing on a 1:100 PDF page and in DXF millimetre space.
_MAX_MEMBER_DISTANCE_MM = 3000.0


def normalise_callout_text(text: str) -> str:
    """Normalise raw drawing text before callout matching.

    Collapses non-breaking/odd whitespace, maps every diameter-symbol variant
    (``%%c``, ``ø``, ``φ`` …) to ``Ø``, so one regex covers all notations.
    """
    text = _DIA_SYMBOL_RE.sub("Ø", text)
    return re.sub(r"[\s ]+", " ", text).strip()


class ReinforcementExtractor:
    """Extracts reinforcement specifications from a parsed drawing."""

    def extract(self, drawing: ParsedDrawing, members: list[DetectedMember]) -> list[ReinforcementSpec]:
        if drawing.scale.detected and drawing.scale.ratio > 0:
            max_member_distance = _MAX_MEMBER_DISTANCE_MM / drawing.scale.ratio
        else:
            max_member_distance = _MAX_MEMBER_DISTANCE

        specs: list[ReinforcementSpec] = []
        for page in drawing.pages:
            page_members = [m for m in members if m.page_index == page.index]
            merged_spans = GeometryEngine.merge_fragmented_text(page)
            for span in merged_spans:
                specs.extend(self._parse_span(span, page.index, page_members, max_member_distance))

        specs = GeometryEngine.remove_duplicate_reinforcement(specs)
        logger.info("Extracted %d reinforcement callout(s)", len(specs))
        return specs

    # ------------------------------------------------------------------ #
    # Per-span parsing
    # ------------------------------------------------------------------ #
    def _parse_span(
        self,
        span: TextSpan,
        page_index: int,
        page_members: list[DetectedMember],
        max_member_distance: float,
    ) -> list[ReinforcementSpec]:
        text = normalise_callout_text(span.text)
        if not text:
            return []

        specs: list[ReinforcementSpec] = []
        for match in _CALLOUT_RE.finditer(text):
            spec = self._build_spec(match, text, span, page_index, page_members, max_member_distance)
            if spec is not None:
                specs.append(spec)
        return specs

    def _build_spec(
        self,
        match: "re.Match[str]",
        text: str,
        span: TextSpan,
        page_index: int,
        page_members: list[DetectedMember],
        max_member_distance: float,
    ) -> ReinforcementSpec | None:
        diameter = int(match.group("dia"))
        if diameter not in STANDARD_DIAMETERS_MM:
            return None

        grade_letter = match.group("grade").upper()
        grade = _GRADE_MAP.get(grade_letter, SteelGrade.UNKNOWN)
        count = int(match.group("count")) if match.group("count") else None

        spacing_mm: float | None = None
        mark_from_suffix: str | None = None
        raw_spacing = match.group("spacing")
        if raw_spacing is not None:
            if raw_spacing.startswith("0"):
                # "-068"-style suffixes are bar-mark references, not spacing:
                # a real spacing is never written with a leading zero.
                mark_from_suffix = raw_spacing
            elif _SPACING_MIN_MM <= int(raw_spacing) <= _SPACING_MAX_MM:
                spacing_mm = float(raw_spacing)
            else:
                return None  # implausible spacing -> not a bar callout

        upper_text = text.upper()
        bend_shape = self._infer_bend_shape(upper_text)
        has_hook = any(keyword in upper_text for keyword in _HOOK_KEYWORDS)
        is_lap = any(keyword in upper_text for keyword in _LAP_KEYWORDS)
        each_way = _EACH_WAY_RE.search(upper_text) is not None
        top_and_bottom = _TOP_BOTTOM_RE.search(upper_text) is not None

        length_match = _LENGTH_RE.search(text)
        length_mm = float(length_match.group(1)) if length_match else None

        mark_match = _MARK_RE.match(text)
        bar_mark = mark_match.group("mark") if mark_match else mark_from_suffix

        nearest_member = self._nearest_member(span, page_members, max_distance=max_member_distance)
        member_id = nearest_member.member_id if nearest_member else None
        member_type = nearest_member.member_type if nearest_member else MemberType.UNKNOWN

        confidence = self._estimate_confidence(span, nearest_member, spacing_mm, count)

        return ReinforcementSpec(
            # The matched group only (not the whole span) so multiple callouts
            # in one span ("2T16+2T20") survive deduplication as distinct bars.
            raw_text=match.group(0).strip(),
            bar_mark=bar_mark,
            member_id=member_id,
            member_type=member_type,
            grade=grade,
            diameter_mm=float(diameter),
            count=count,
            spacing_mm=spacing_mm,
            bend_shape=bend_shape,
            has_hook=has_hook,
            is_lap=is_lap,
            each_way=each_way,
            top_and_bottom=top_and_bottom,
            length_mm=length_mm,
            page_index=page_index,
            confidence=confidence,
            source_bbox=span.bbox,
        )

    @staticmethod
    def _infer_bend_shape(upper_text: str) -> BendShape:
        if any(keyword in upper_text for keyword in _LINK_KEYWORDS):
            return BendShape.CLOSED_LINK
        if any(keyword in upper_text for keyword in _U_BEND_KEYWORDS):
            return BendShape.U_BEND
        if any(keyword in upper_text for keyword in _L_BEND_KEYWORDS):
            return BendShape.L_BEND
        if any(keyword in upper_text for keyword in _HOOK_KEYWORDS):
            return BendShape.HOOKED
        return BendShape.STRAIGHT

    @staticmethod
    def _nearest_member(
        span: TextSpan, page_members: list[DetectedMember], max_distance: float = _MAX_MEMBER_DISTANCE
    ) -> DetectedMember | None:
        best: DetectedMember | None = None
        best_dist = float("inf")
        for member in page_members:
            reference = member.bbox.center if member.bbox else None
            if reference is None:
                continue
            dist = reference.distance_to(span.center)
            if dist < best_dist:
                best_dist = dist
                best = member
        return best if best is not None and best_dist <= max_distance else None

    @staticmethod
    def _estimate_confidence(
        span: TextSpan, member: DetectedMember | None, spacing_mm: float | None, count: int | None
    ) -> float:
        score = 0.4 + (0.2 if span.source == "vector" else 0.2 * span.confidence)
        if member is not None:
            score += 0.25
        if spacing_mm is not None or count is not None:
            score += 0.15
        return round(min(1.0, score), 3)
