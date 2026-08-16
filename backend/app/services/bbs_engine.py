"""Bar Bending Schedule (BBS) generation.

Turns validated :class:`ReinforcementSpec` + :class:`DetectedMember` pairs
into fabrication-ready :class:`BBSItem` rows: shape code, cutting length,
quantity, and weight.

Engineering constants used here (bend deduction, hook allowance, tension lap
factor) are documented, conservative simplifications of BS 8666 practice —
real fabrication should confirm against project-specific bending schedules.
A :class:`BBSItem` is only emitted when its cutting length AND quantity can
both be resolved from the extracted data; unresolved specs are returned
separately so the report layer can surface them as missing information
instead of the engine fabricating a number it cannot support.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.schemas.bbs import BarBendingSchedule, BBSItem
from app.schemas.enums import BendShape, MemberType
from app.schemas.reinforcement import DetectedMember, ReinforcementSpec

logger = get_logger(__name__)

# mm deducted per 90-degree bend (industry rule-of-thumb: ~2x bar diameter).
BEND_DEDUCTION_FACTOR = 2.0

# mm added per standard 135-180deg hook (bend radius + straight extension,
# simplified BS4466-style allowance expressed as a diameter multiple).
HOOK_ALLOWANCE_FACTOR = 9.0

# Simplified tension lap length assumption: 40 x bar diameter.
TENSION_LAP_FACTOR = 40.0

# Number of 90-degree-equivalent bends around a closed rectangular link/stirrup.
_LINK_BEND_COUNT = 4

_SHAPE_CODE_MAP = {
    BendShape.STRAIGHT: "00",
    BendShape.L_BEND: "11",
    BendShape.U_BEND: "21",
    BendShape.CLOSED_LINK: "51",
    BendShape.HOOKED: "98",
    BendShape.UNKNOWN: "00",
}


@dataclass
class UnresolvedSpec:
    """A reinforcement spec that could not be scheduled, and why."""

    spec: ReinforcementSpec
    reason: str


def unit_weight_kg_per_m(diameter_mm: float) -> float:
    """Standard steel-bar unit weight formula: d^2 / 162 (kg/m, d in mm)."""
    return round((diameter_mm**2) / 162.0, 4)


def bend_deduction(diameter_mm: float) -> float:
    return BEND_DEDUCTION_FACTOR * diameter_mm


def hook_allowance(diameter_mm: float) -> float:
    return HOOK_ALLOWANCE_FACTOR * diameter_mm


def lap_length(diameter_mm: float) -> float:
    return TENSION_LAP_FACTOR * diameter_mm


def shape_code(bend_shape: BendShape) -> str:
    return _SHAPE_CODE_MAP.get(bend_shape, "00")


class BBSEngine:
    """Generates a Bar Bending Schedule from reinforcement + member data."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def generate(
        self, job_id: str, specs: list[ReinforcementSpec], members: list[DetectedMember]
    ) -> tuple[BarBendingSchedule, list[UnresolvedSpec]]:
        members_by_id = {m.member_id: m for m in members if m.member_id}
        items: list[BBSItem] = []
        unresolved: list[UnresolvedSpec] = []

        for index, spec in enumerate(specs, start=1):
            member = members_by_id.get(spec.member_id) if spec.member_id else None
            cutting_length = self._cutting_length_mm(spec, member)
            if cutting_length is None:
                unresolved.append(
                    UnresolvedSpec(spec=spec, reason="cutting length could not be determined")
                )
                continue

            quantity = self._resolve_quantity(spec, member)
            if quantity is None:
                unresolved.append(UnresolvedSpec(spec=spec, reason="bar quantity could not be determined"))
                continue

            unit_weight = unit_weight_kg_per_m(spec.diameter_mm)
            total_length_m = round((cutting_length / 1000.0) * quantity, 3)
            total_weight = round(unit_weight * total_length_m, 3)

            items.append(
                BBSItem(
                    bar_mark=spec.bar_mark or f"BM-{index:03d}",
                    member=member.label if member else (spec.member_id or "UNASSIGNED"),
                    member_type=(member.member_type if member else spec.member_type).value,
                    diameter_mm=spec.diameter_mm,
                    shape_code=shape_code(spec.bend_shape),
                    steel_grade=spec.grade.value,
                    a_mm=round(cutting_length, 1),
                    cutting_length_mm=round(cutting_length, 1),
                    quantity=quantity,
                    total_length_m=total_length_m,
                    unit_weight_kg_per_m=unit_weight,
                    total_weight_kg=total_weight,
                    remarks=self._remarks(spec),
                )
            )

        schedule = BarBendingSchedule(job_id=job_id, items=items)
        logger.info(
            "BBS generated for job %s: %d item(s), %d unresolved", job_id, len(items), len(unresolved)
        )
        return schedule, unresolved

    # ------------------------------------------------------------------ #
    # Cutting length
    # ------------------------------------------------------------------ #
    def _cutting_length_mm(self, spec: ReinforcementSpec, member: DetectedMember | None) -> float | None:
        base = self._base_length_mm(spec, member)
        if base is None:
            return None

        if spec.bend_shape not in (BendShape.CLOSED_LINK,):
            if spec.has_hook:
                base += 2 * hook_allowance(spec.diameter_mm)
            elif spec.bend_shape in (BendShape.L_BEND,):
                base -= bend_deduction(spec.diameter_mm)
            elif spec.bend_shape in (BendShape.U_BEND,):
                base -= 2 * bend_deduction(spec.diameter_mm)

        if spec.is_lap:
            base += lap_length(spec.diameter_mm)

        return base if base > 0 else None

    def _base_length_mm(self, spec: ReinforcementSpec, member: DetectedMember | None) -> float | None:
        if spec.length_mm is not None:
            return spec.length_mm

        if member is None:
            return None

        if spec.bend_shape == BendShape.CLOSED_LINK:
            if member.width_mm is None or member.depth_mm is None:
                return None
            cover = self.settings.default_concrete_cover_mm
            a = member.depth_mm - 2 * cover
            b = member.width_mm - 2 * cover
            if a <= 0 or b <= 0:
                return None
            perimeter = 2 * (a + b)
            return perimeter - _LINK_BEND_COUNT * bend_deduction(spec.diameter_mm) + 2 * hook_allowance(
                spec.diameter_mm
            )

        if member.member_type == MemberType.BEAM and member.span_length_mm is not None:
            return member.span_length_mm

        if member.member_type == MemberType.COLUMN and member.span_length_mm is not None:
            return member.span_length_mm

        if member.member_type in (MemberType.WALL, MemberType.SLAB, MemberType.FOOTING):
            return member.span_length_mm

        return None

    # ------------------------------------------------------------------ #
    # Quantity
    # ------------------------------------------------------------------ #
    @staticmethod
    def _resolve_quantity(spec: ReinforcementSpec, member: DetectedMember | None) -> int | None:
        # E.W. doubles the bars (both plan directions); T&B / each-face doubles
        # again (two layers). Only applied to spacing-derived quantities — an
        # explicit count is taken as the total the detailer wrote.
        multiplier = (2 if spec.each_way else 1) * (2 if spec.top_and_bottom else 1)

        if spec.count is not None:
            return spec.count

        if spec.spacing_mm is not None and member is not None and member.span_length_mm:
            per_run = int(math.floor(member.span_length_mm / spec.spacing_mm)) + 1
            return per_run * multiplier

        return None

    @staticmethod
    def _remarks(spec: ReinforcementSpec) -> str | None:
        notes = []
        if spec.is_lap:
            notes.append("lapped")
        if spec.has_hook:
            notes.append("hooked end(s)")
        if spec.each_way:
            notes.append("each way")
        if spec.top_and_bottom:
            notes.append("top & bottom / each face")
        if spec.confidence < 0.6:
            notes.append("low extraction confidence")
        return "; ".join(notes) if notes else None
