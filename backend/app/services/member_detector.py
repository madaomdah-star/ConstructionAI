"""Structural member detection.

Identifies beams, columns, slabs, footings, and walls from a parsed drawing
using two signals: (1) drawing tag labels (``B1``, ``C2``, ``F3``, ``S1``,
``W1``-style text) and (2) rectangular outline geometry reconstructed from
vector line work, which is associated to the nearest label to recover the
member's footprint/cross-section.
"""

from __future__ import annotations

import re
from itertools import count as _counter

from app.core.logging import get_logger
from app.schemas.drawing import PageContent, ParsedDrawing
from app.schemas.enums import MemberType
from app.schemas.geometry import BoundingBox, Line, TextSpan
from app.schemas.reinforcement import DetectedMember

logger = get_logger(__name__)

# Member label prefixes. Deliberately disjoint from reinforcement grade letters
# (T/R/H/Y) so a bar callout like "5T16-200" can never be mistaken for a member tag.
_LABEL_PATTERNS: dict[MemberType, re.Pattern[str]] = {
    MemberType.BEAM: re.compile(r"\bB\.?-?(\d{1,3})([A-Za-z])?\b"),
    MemberType.COLUMN: re.compile(r"\bC\.?-?(\d{1,3})([A-Za-z])?\b"),
    MemberType.FOOTING: re.compile(r"\b(?:F|FTG)\.?-?(\d{1,3})([A-Za-z])?\b"),
    MemberType.SLAB: re.compile(r"\bS\.?-?(\d{1,3})([A-Za-z])?\b"),
    MemberType.WALL: re.compile(r"\bW\.?-?(\d{1,3})([A-Za-z])?\b"),
}

_MAX_LABEL_TO_RECT_DISTANCE = 200.0  # drawing units (pt)
_ENDPOINT_EPSILON = 0.75

# A rectangle enclosing more than this many member tags is a border, viewport
# or detail frame, not a single member's footprint.
_MAX_LABELS_INSIDE_RECT = 2


class MemberDetector:
    """Detects structural members on a parsed drawing."""

    def detect(self, drawing: ParsedDrawing) -> list[DetectedMember]:
        members: list[DetectedMember] = []
        id_counter = _counter(1)

        for page in drawing.pages:
            labels = self._match_labels(page)
            label_centers = [span.center for _, span in labels]
            rectangles = [
                rect
                for rect in self._find_rectangles(page.lines)
                if sum(rect.contains(center) for center in label_centers) <= _MAX_LABELS_INSIDE_RECT
            ]
            used_rects: set[int] = set()
            for member_type, span in labels:
                rect = self._nearest_rectangle(span, rectangles, used_rects)
                confidence = 0.9 if rect is not None else 0.5
                members.append(
                    DetectedMember(
                        member_id=f"M{next(id_counter):04d}",
                        member_type=member_type,
                        label=span.text.strip(),
                        bbox=rect,
                        page_index=page.index,
                        confidence=confidence,
                    )
                )

        logger.info("Detected %d member(s) across %d page(s)", len(members), drawing.page_count)
        return members

    # ------------------------------------------------------------------ #
    # Label matching
    # ------------------------------------------------------------------ #
    @staticmethod
    def _match_labels(page: PageContent) -> list[tuple[MemberType, TextSpan]]:
        matches: list[tuple[MemberType, TextSpan]] = []
        for span in page.text_spans:
            token = span.text.strip()
            if len(token) > 12:
                continue
            for member_type, pattern in _LABEL_PATTERNS.items():
                if pattern.fullmatch(token):
                    matches.append((member_type, span))
                    break
        return matches

    # ------------------------------------------------------------------ #
    # Rectangle reconstruction
    # ------------------------------------------------------------------ #
    @staticmethod
    def _find_rectangles(lines: list[Line]) -> list[BoundingBox]:
        """Reconstruct closed axis-aligned rectangles from consecutive line runs.

        The PDF parser emits a rectangle's four edges as consecutive
        :class:`Line` entries in winding order, so a closed 4-edge chain that
        alternates horizontal/vertical and returns to its start point is
        recovered directly from list order.
        """
        rectangles: list[BoundingBox] = []
        i = 0
        n = len(lines)
        while i + 3 < n:
            chain = lines[i : i + 4]
            if MemberDetector._is_closed_rectangle(chain):
                xs = [chain[0].start.x, chain[0].end.x, chain[1].end.x, chain[2].end.x]
                ys = [chain[0].start.y, chain[0].end.y, chain[1].end.y, chain[2].end.y]
                rectangles.append(BoundingBox(x0=min(xs), y0=min(ys), x1=max(xs), y1=max(ys)))
                i += 4
            else:
                i += 1
        return rectangles

    @staticmethod
    def _is_closed_rectangle(chain: list[Line]) -> bool:
        if len(chain) != 4:
            return False
        for a, b in zip(chain, chain[1:]):
            if a.end.distance_to(b.start) > _ENDPOINT_EPSILON:
                return False
        if chain[-1].end.distance_to(chain[0].start) > _ENDPOINT_EPSILON:
            return False
        orientations = [line.is_horizontal or line.is_vertical for line in chain]
        if not all(orientations):
            return False
        xs = {round(chain[0].start.x, 1), round(chain[1].start.x, 1)}
        ys = {round(chain[0].start.y, 1), round(chain[1].start.y, 1)}
        return len(xs) <= 2 and len(ys) <= 2

    # ------------------------------------------------------------------ #
    # Label <-> rectangle association
    # ------------------------------------------------------------------ #
    @staticmethod
    def _nearest_rectangle(
        span: TextSpan, rectangles: list[BoundingBox], used: set[int]
    ) -> BoundingBox | None:
        best_idx: int | None = None
        best_dist = float("inf")
        for idx, rect in enumerate(rectangles):
            if idx in used:
                continue
            dist = rect.center.distance_to(span.center)
            if dist < best_dist:
                best_dist = dist
                best_idx = idx
        if best_idx is not None and best_dist <= _MAX_LABEL_TO_RECT_DISTANCE:
            used.add(best_idx)
            return rectangles[best_idx]
        return None
