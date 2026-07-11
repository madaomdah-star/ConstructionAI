"""Reinforcement callout extraction.

Parses bar-schedule notation out of drawing text — e.g. ``5T16-200``,
``T12@150``, ``3-T20``, ``01: 4T25 HOOK`` — into structured
:class:`ReinforcementSpec` records, and associates each callout with the
nearest detected member so downstream engines can resolve real dimensions.

This is text-pattern extraction grounded in reinforcement detailing
convention (grade letter + diameter + optional count/spacing/keywords), not
free-form OCR guessing: every field is only populated when the notation
unambiguously implies it.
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

# "5T16-200", "8 T 12 @ 150", "3-T20", "T12-200", "R10@300"
_CALLOUT_RE = re.compile(
    r"(?:(?P<count>\d{1,3})\s*[-xX]?\s*)?"
    r"(?P<grade>[TRHY])\s*(?P<dia>\d{1,2})"
    r"(?:\s*[-@]\s*(?P<spacing>\d{2,4}))?",
)

# Leading bar-mark token, e.g. "01:", "BM-04 -" before the callout.
_MARK_RE = re.compile(r"^(?P<mark>[A-Za-z0-9]{1,6})\s*[:\-]\s*(?=\d*\s*[TRHY]\s*\d)")

# Explicit length dimensioning, e.g. "L=3200", "L = 3200mm".
_LENGTH_RE = re.compile(r"\bL\s*=\s*(\d{3,6})\b", re.IGNORECASE)

_GRADE_MAP = {"T": SteelGrade.HIGH, "H": SteelGrade.HIGH, "Y": SteelGrade.HIGH, "R": SteelGrade.MILD}

_LINK_KEYWORDS = ("LINK", "STIRRUP", "TIE")
_U_BEND_KEYWORDS = ("U-BAR", "U BAR", "UBAR")
_L_BEND_KEYWORDS = ("BENT", "L-BAR", "CRANK", "CRANKED")
_HOOK_KEYWORDS = ("HOOK",)
_LAP_KEYWORDS = ("LAP", "LAPPED", "SPLICE")

_MAX_MEMBER_DISTANCE = 250.0  # drawing units (pt)


class ReinforcementExtractor:
    """Extracts reinforcement specifications from a parsed drawing."""

    def extract(self, drawing: ParsedDrawing, members: list[DetectedMember]) -> list[ReinforcementSpec]:
        specs: list[ReinforcementSpec] = []
        for page in drawing.pages:
            page_members = [m for m in members if m.page_index == page.index]
            merged_spans = GeometryEngine.merge_fragmented_text(page)
            for span in merged_spans:
                spec = self._parse_span(span, page.index, page_members)
                if spec is not None:
                    specs.append(spec)

        specs = GeometryEngine.remove_duplicate_reinforcement(specs)
        logger.info("Extracted %d reinforcement callout(s)", len(specs))
        return specs

    # ------------------------------------------------------------------ #
    # Per-span parsing
    # ------------------------------------------------------------------ #
    def _parse_span(
        self, span: TextSpan, page_index: int, page_members: list[DetectedMember]
    ) -> ReinforcementSpec | None:
        match = _CALLOUT_RE.search(span.text)
        if not match:
            return None

        grade_letter = match.group("grade").upper()
        grade = _GRADE_MAP.get(grade_letter, SteelGrade.UNKNOWN)
        diameter_mm = float(match.group("dia"))
        count = int(match.group("count")) if match.group("count") else None
        spacing_mm = float(match.group("spacing")) if match.group("spacing") else None

        upper_text = span.text.upper()
        bend_shape = self._infer_bend_shape(upper_text)
        has_hook = any(keyword in upper_text for keyword in _HOOK_KEYWORDS)
        is_lap = any(keyword in upper_text for keyword in _LAP_KEYWORDS)

        length_match = _LENGTH_RE.search(span.text)
        length_mm = float(length_match.group(1)) if length_match else None

        mark_match = _MARK_RE.match(span.text.strip())
        bar_mark = mark_match.group("mark") if mark_match else None

        nearest_member = self._nearest_member(span, page_members)
        member_id = nearest_member.member_id if nearest_member else None
        member_type = nearest_member.member_type if nearest_member else MemberType.UNKNOWN

        confidence = self._estimate_confidence(span, nearest_member, spacing_mm, count)

        return ReinforcementSpec(
            raw_text=span.text.strip(),
            bar_mark=bar_mark,
            member_id=member_id,
            member_type=member_type,
            grade=grade,
            diameter_mm=diameter_mm,
            count=count,
            spacing_mm=spacing_mm,
            bend_shape=bend_shape,
            has_hook=has_hook,
            is_lap=is_lap,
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
