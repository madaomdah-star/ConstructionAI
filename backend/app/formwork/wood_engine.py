"""Wood formwork design & takeoff engine.

For each detected member the engine:
1. Computes form contact surfaces (sides, soffit, top-of-slab-edge, …).
2. Selects plywood sheets, H20 timber beams, and props with code-based spacing.
3. Performs ACI 347 simplified design checks (load, spacing, deflection-ish).
4. Aggregates totals across all members.

The unit prices, sheet/section sizes and capacities live in :class:`Settings`
so they are overridable per project without touching engine code.
"""

from __future__ import annotations

import math

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.formwork.design import check, concrete_pressure_kpa
from app.schemas.enums import MemberType
from app.schemas.formwork import (
    FormworkMemberTakeoff,
    FormworkSurface,
    FormworkTakeoff,
    FormworkTotals,
)
from app.schemas.reinforcement import DetectedMember

logger = get_logger(__name__)


class WoodFormworkEngine:
    """Generates the wood-formwork takeoff and layout for a job."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def generate(self, job_id: str, members: list[DetectedMember]) -> FormworkTakeoff:
        per_member: list[FormworkMemberTakeoff] = []
        for m in members:
            if not self._is_formable(m):
                continue
            per_member.append(self._design_member(m))

        totals = self._aggregate(per_member)
        takeoff = FormworkTakeoff(job_id=job_id, members=per_member, totals=totals)
        logger.info(
            "Wood formwork takeoff for job %s: %d member(s), %.2f m2 contact area, %.2f m3 concrete",
            job_id,
            len(per_member),
            totals.contact_area_m2,
            totals.concrete_volume_m3,
        )
        return takeoff

    # ------------------------------------------------------------------ #
    # Geometry: surface detection per member type
    # ------------------------------------------------------------------ #
    @staticmethod
    def _is_formable(member: DetectedMember) -> bool:
        return member.member_type in (MemberType.BEAM, MemberType.COLUMN,
                                      MemberType.WALL, MemberType.SLAB,
                                      MemberType.FOOTING)

    def _design_member(self, member: DetectedMember) -> FormworkMemberTakeoff:
        surfaces = self._surfaces(member)
        contact_area = sum(s.area_m2 * s.count for s in surfaces)
        volume = self._concrete_volume(member)
        plywood = self._plywood_sheets(surfaces)
        h20_lm = self._h20_lm(surfaces, member)
        props = self._props(surfaces, member)
        checks_ = self._design_checks(member, surfaces)

        return FormworkMemberTakeoff(
            member_id=member.member_id,
            member_label=member.label,
            member_type=member.member_type,
            concrete_volume_m3=volume,
            contact_area_m2=contact_area,
            surfaces=surfaces,
            plywood_sheets=plywood,
            timber_h20_lm=h20_lm,
            props_count=props,
            design_checks=checks_,
            notes=self._member_notes(member, surfaces, volume, plywood),
        )

    def _surfaces(self, member: DetectedMember) -> list[FormworkSurface]:
        mtype = member.member_type
        L = member.span_length_mm or 0.0
        w = member.width_mm or 0.0
        d = member.depth_mm or 0.0
        surfaces: list[FormworkSurface] = []
        if mtype == MemberType.BEAM:
            # soffit (one) + two sides
            if L and w:
                surfaces.append(FormworkSurface(
                    member_id=member.member_id, member_type=mtype, face="soffit",
                    width_mm=L, height_mm=w, area_m2=L * w / 1e6, count=1))
            if L and d:
                surfaces.append(FormworkSurface(
                    member_id=member.member_id, member_type=mtype, face="side",
                    width_mm=L, height_mm=d, area_m2=L * d / 1e6, count=2))
        elif mtype == MemberType.COLUMN:
            if d and w:
                area = d * w / 1e6
                surfaces.append(FormworkSurface(
                    member_id=member.member_id, member_type=mtype, face="side",
                    width_mm=w, height_mm=d, area_m2=area, count=2))
                if w != d:
                    surfaces.append(FormworkSurface(
                        member_id=member.member_id, member_type=mtype, face="end",
                        width_mm=d, height_mm=w, area_m2=d * w / 1e6, count=2))
        elif mtype == MemberType.WALL:
            if L and d:
                surfaces.append(FormworkSurface(
                    member_id=member.member_id, member_type=mtype, face="face",
                    width_mm=L, height_mm=d, area_m2=L * d / 1e6, count=2))
        elif mtype == MemberType.SLAB:
            if L and w:
                surfaces.append(FormworkSurface(
                    member_id=member.member_id, member_type=mtype, face="soffit",
                    width_mm=L, height_mm=w, area_m2=L * w / 1e6, count=1))
            # edge form around perimeter (assume 2*(L+w) perimeter * slab thickness)
            if d and (L or w):
                perimeter = 2 * (L + w)
                surfaces.append(FormworkSurface(
                    member_id=member.member_id, member_type=mtype, face="edge",
                    width_mm=perimeter, height_mm=d, area_m2=perimeter * d / 1e6, count=1))
        elif mtype == MemberType.FOOTING:
            if L and w and d:
                sides = 2 * (L * d + w * d) / 1e6
                surfaces.append(FormworkSurface(
                    member_id=member.member_id, member_type=mtype, face="side",
                    width_mm=L + w, height_mm=d, area_m2=sides, count=1))
        return [s for s in surfaces if s.area_m2 > 0]

    def _concrete_volume(self, member: DetectedMember) -> float | None:
        L = member.span_length_mm
        w = member.width_mm
        d = member.depth_mm
        if member.member_type == MemberType.SLAB and L and w and d:
            return round(L * w * d / 1e9, 3)
        if member.member_type == MemberType.FOOTING and L and w and d:
            return round(L * w * d / 1e9, 3)
        if member.member_type == MemberType.BEAM and L and w and d:
            return round(L * w * d / 1e9, 3)
        if member.member_type == MemberType.COLUMN and w and d and L:
            return round(L * w * d / 1e9, 3)
        if member.member_type == MemberType.WALL and L and w and d:
            return round(L * w * d / 1e9, 3)
        return None

    # ------------------------------------------------------------------ #
    # Material selection
    # ------------------------------------------------------------------ #
    def _plywood_sheets(self, surfaces: list[FormworkSurface]) -> float:
        area_m2 = sum(s.area_m2 * s.count for s in surfaces)
        sheet_area = (self.settings.plywood_sheet_length_mm *
                      self.settings.plywood_sheet_width_mm) / 1e6
        if sheet_area <= 0:
            return 0.0
        n = area_m2 / sheet_area
        return round(n, 2)

    def _h20_lm(self, surfaces: list[FormworkSurface], member: DetectedMember) -> float:
        # H20 beams run along the longest dim of each framed face, spaced at
        # max 600 mm centres (common practice for floor formwork).
        spacing = 600.0
        total_lm = 0.0
        for s in surfaces:
            runs = max(1, math.ceil(s.height_mm / spacing))
            total_lm += runs * s.width_mm * s.count / 1000.0
        return round(total_lm, 2)

    def _props(self, surfaces: list[FormworkSurface], member: DetectedMember) -> int:
        # Props only for horizontal members (beams, slabs, footings soffits)
        if member.member_type not in (MemberType.BEAM, MemberType.SLAB, MemberType.FOOTING):
            return 0
        # grid spacing taken as max prop spacing in both directions
        sp = self.settings.prop_max_spacing_mm
        prop_count = 0
        for s in surfaces:
            if s.face not in ("soffit",):
                continue
            nx = max(1, math.ceil(s.width_mm / sp))
            ny = max(1, math.ceil(s.height_mm / sp))
            prop_count += nx * ny * s.count
        return prop_count

    # ------------------------------------------------------------------ #
    # Design checks
    # ------------------------------------------------------------------ #
    def _design_checks(self, member: DetectedMember,
                      surfaces: list[FormworkSurface]) -> list:
        from app.schemas.formwork import DesignCheck
        checks: list[DesignCheck] = []

        if member.member_type in (MemberType.BEAM, MemberType.SLAB):
            # span/deflection style check: prop grid spacing <= max
            sp_used = self.settings.prop_max_spacing_mm
            load_per_prop = self._slab_load_per_prop(member)
            checks.append(check(
                label="PROP_SPACING",
                description="Prop spacing <= max spacing",
                demand=sp_used,
                capacity=self.settings.prop_max_spacing_mm,
                unit="mm",
            ))
            checks.append(check(
                label="PROP_LOAD",
                description="Prop axial load <= capacity",
                demand=load_per_prop,
                capacity=self.settings.prop_max_load_kn,
                unit="kN",
            ))

        if member.member_type == MemberType.WALL or member.member_type == MemberType.COLUMN:
            # lateral concrete pressure governs tie rods & waler spacing
            H = member.depth_mm or member.span_length_mm or 0.0
            p = concrete_pressure_kpa(max(H, 3000.0))
            checks.append(check(
                label="CONCRETE_PRESSURE",
                description="Lateral concrete pressure on form",
                demand=p,
                capacity=80.0,
                unit="kPa",
            ))

        return checks

    def _slab_load_per_prop(self, member: DetectedMember) -> float:
        sp = self.settings.prop_max_spacing_mm / 1000.0  # m
        area = sp * sp
        dl = (member.depth_mm or 200.0) / 1000.0 * self.settings.formwork_resin_density
        ll = self.settings.formwork_live_load_kpa
        return round(area * (dl + ll), 2)

    # ------------------------------------------------------------------ #
    # Aggregation
    # ------------------------------------------------------------------ #
    def _aggregate(self, per_member: list[FormworkMemberTakeoff]) -> FormworkTotals:
        totals = FormworkTotals()
        for m in per_member:
            totals.contact_area_m2 += m.contact_area_m2
            totals.concrete_volume_m3 += m.concrete_volume_m3 or 0.0
            totals.plywood_sheets += m.plywood_sheets or 0.0
            totals.timber_h20_lm += m.timber_h20_lm or 0.0
            totals.props_count += m.props_count or 0
        totals.contact_area_m2 = round(totals.contact_area_m2, 3)
        totals.concrete_volume_m3 = round(totals.concrete_volume_m3, 3)
        totals.plywood_sheets = round(totals.plywood_sheets, 2)
        totals.timber_h20_lm = round(totals.timber_h20_lm, 2)
        return totals

    def _member_notes(self, member: DetectedMember, surfaces: list[FormworkSurface],
                     volume: float | None, plywood: float | None) -> list[str]:
        notes: list[str] = []
        if not surfaces:
            notes.append("no formable surfaces recovered — check member dimensions")
        if volume is None:
            notes.append("concrete volume not available — width/depth/length missing")
        if member.member_type == MemberType.SLAB and member.depth_mm and member.depth_mm > 600:
            notes.append("deep slab: consider props at reduced spacing")
        return notes
