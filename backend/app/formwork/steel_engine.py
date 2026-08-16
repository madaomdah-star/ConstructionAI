"""Steel formwork design & material takeoff engine.

Designs the steel-only formwork overlay for walls/columns (vertical elements
governed by lateral concrete pressure) and beams/slabs (carries walers as
secondary bearers above props). Outputs include:

- Design lateral concrete pressure (kPa).
- Waler & soldier spacing, tie rod count + linear metres, wing nuts.
- Simplified ACI 347 / EN 12812 design checks (bending, tie rod capacity,
  spacing limits, prop/bracing demand).
- Rental-period schedule (max periods across members -> rental takeoff).
"""

from __future__ import annotations

import math

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.formwork.design import check, concrete_pressure_kpa
from app.schemas.enums import MemberType
from app.schemas.reinforcement import DetectedMember
from app.schemas.steel_formwork import (
    SteelFormworkComponent,
    SteelFormworkDesign,
    SteelFormworkTakeoff,
    SteelFormworkTotals,
)

logger = get_logger(__name__)


class SteelFormworkEngine:
    """Generates the steel-formwork design and takeoff for a job."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    # ------------------------------------------------------------------ #
    def generate(self, job_id: str, members: list[DetectedMember]) -> SteelFormworkTakeoff:
        designs: list[SteelFormworkDesign] = []
        for m in members:
            if m.member_type not in (MemberType.WALL, MemberType.COLUMN,
                                     MemberType.BEAM, MemberType.SLAB,
                                     MemberType.FOOTING):
                continue
            designs.append(self._design(m))

        totals = self._aggregate(designs)
        takeoff = SteelFormworkTakeoff(job_id=job_id, members=designs, totals=totals)
        logger.info(
            "Steel formwork design for job %s: %d member(s), %d tie rods, rental peak %d days",
            job_id,
            len(designs),
            totals.tie_rods_count,
            totals.rental_period_days_max,
        )
        return takeoff

    # ------------------------------------------------------------------ #
    def _design(self, member: DetectedMember) -> SteelFormworkDesign:
        mtype = member.member_type
        if mtype in (MemberType.WALL, MemberType.COLUMN):
            return self._design_vertical(member)
        return self._design_horizontal(member)

    # ------------------------------------------------------------------ #
    # Vertical (walls, columns): tie rods + walers + soldiers
    # ------------------------------------------------------------------ #
    def _design_vertical(self, member: DetectedMember) -> SteelFormworkDesign:
        L = member.span_length_mm or 0.0
        H = member.depth_mm or 0.0
        if member.member_type == MemberType.COLUMN:
            L = max(L, H)  # column length = its height
            H = L
        p = concrete_pressure_kpa(max(H, 3000.0))
        waler_spacing = self._waler_spacing_for_pressure(p)
        soldier_spacing = self.settings.soldier_max_spacing_mm
        tie_spacing_v = waler_spacing  # tie per waler level
        tie_spacing_h = soldier_spacing

        area = (L + 0) * H / 1e6  # m2 of one face
        walers_pair = bool(L and H)

        rows = max(1, math.ceil(H / tie_spacing_v))
        cols = max(1, math.ceil(L / tie_spacing_h))
        ties_per_face = rows * cols
        tie_rod_lm_per_member = round(ties_per_face * max(soldier_spacing, H) / 1000.0, 2)

        components: list[SteelFormworkComponent] = []
        if walers_pair:
            components.append(SteelFormworkComponent(
                kind="waler", role="primary",
                length_mm=L, section="C200",
                count=2 * rows,  # both faces
            ))
            components.append(SteelFormworkComponent(
                kind="soldier", role="vertical",
                length_mm=H, section=" soldiers-pair",
                count=2 * math.ceil(L / soldier_spacing),
            ))
        components.append(SteelFormworkComponent(
            kind="tie_rod", role="lateral-tie",
            length_mm=soldier_spacing, section=f"DW{int(self.settings.steel_tie_rod_diameter_mm)}",
            count=ties_per_face,
        ))
        components.append(SteelFormworkComponent(
            kind="wing_nut", role="waler-anchor", count=ties_per_face * 2,
        ))

        checks = [
            check("CONCRETE_PRESSURE",
                  "Lateral concrete pressure on form",
                  p, capacity=80.0, unit="kPa"),
            check("TIE_SPACING_H",
                  "Horizontal tie spacing <= max soldier spacing",
                  demand=soldier_spacing,
                  capacity=self.settings.soldier_max_spacing_mm,
                  unit="mm"),
            check("TIE_TENSION",
                  "Tension per tie <= tie-rod capacity",
                  demand=round(p * soldier_spacing / 1000.0 * tie_spacing_v / 1000.0, 2),
                  capacity=self.settings.steel_tie_rod_capacity_kn,
                  unit="kN"),
            check("WALER_BENDING",
                  "Bending on waler <= waler bending capacity",
                  demand=round(p * (waler_spacing / 1000.0) ** 2 / 8.0, 2),
                  capacity=self.settings.steel_waler_bending_capacity_knm,
                  unit="kNm"),
        ]

        return SteelFormworkDesign(
            member_id=member.member_id,
            member_label=member.label,
            member_type=member.member_type,
            concrete_pressure_kpa=p,
            waler_spacing_mm=waler_spacing,
            soldier_spacing_mm=soldier_spacing,
            tie_rod_spacing_mm=tie_spacing_v,
            components=components,
            design_checks=checks,
            rental_period_days=self.settings.steel_formwork_default_rental_days,
            notes=self._vertical_notes(p, waler_spacing, ties_per_face, area),
        )

    def _waler_spacing_for_pressure(self, pressure_kpa: float) -> float:
        # Waler acts as continuous beam over ties, span = soldier spacing s.
        # M_max = w*s^2 / 8 (uniform pressure along waler).
        # Solve for s so M <= capacity. Capacity in kNm.
        cap = self.settings.steel_waler_bending_capacity_knm  # kNm per metre width
        if pressure_kpa <= 0 or cap <= 0:
            return self.settings.steel_waler_max_spacing_mm
        # Avoid extreme values; clamp spacing within configured limits.
        s_mm = math.sqrt(8.0 * cap / pressure_kpa) * 1000.0
        s_mm = min(s_mm, self.settings.steel_waler_max_spacing_mm)
        return max(round(s_mm, 0), 300.0)

    # ------------------------------------------------------------------ #
    # Horizontal (beams, slabs, footings): props + walers as bearers
    # ------------------------------------------------------------------ #
    def _design_horizontal(self, member: DetectedMember) -> SteelFormworkDesign:
        L = member.span_length_mm or 0.0
        w = member.width_mm or 0.0
        if member.member_type == MemberType.SLAB:
            pass  # (L, w) are the slab plan dims
        depth = member.depth_mm or 0.0

        prop_grid = self.settings.prop_max_spacing_mm
        walers = max(1, math.ceil(L / prop_grid))  # bearers under formwork, run along w
        runs_along_l = max(1, math.ceil(w / prop_grid))
        # bearing scaffolding units (cuplock-style) underneath
        scaffold_units = walers * runs_along_l
        components: list[SteelFormworkComponent] = [
            SteelFormworkComponent(
                kind="waler", role="primary bearer",
                length_mm=w, section="C200",
                count=walers,
            ),
        ]
        if member.member_type in (MemberType.BEAM, MemberType.SLAB):
            components.append(SteelFormworkComponent(
                kind="scaffold_unit", role="cuplock",
                count=scaffold_units,
            ))

        checks = [
            check("PROP_SPACING",
                  "Prop spacing <= max prop spacing",
                  demand=prop_grid,
                  capacity=self.settings.prop_max_spacing_mm,
                  unit="mm"),
            check("WALER_BENDING",
                  "Bearer bending <= capacity",
                  demand=round((self.settings.formwork_resin_density *
                               (depth / 1000.0) +
                               self.settings.formwork_live_load_kpa) *
                               (prop_grid / 1000.0) ** 2 / 8.0, 2),
                  capacity=self.settings.steel_waler_bending_capacity_knm,
                  unit="kNm"),
        ]

        return SteelFormworkDesign(
            member_id=member.member_id,
            member_label=member.label,
            member_type=member.member_type,
            concrete_pressure_kpa=None,
            waler_spacing_mm=None,
            soldier_spacing_mm=None,
            tie_rod_spacing_mm=None,
            components=components,
            design_checks=checks,
            rental_period_days=self.settings.steel_formwork_default_rental_days,
            notes=self._horizontal_notes(L, w, depth, scaffold_units),
        )

    # ------------------------------------------------------------------ #
    def _aggregate(self, designs: list[SteelFormworkDesign]) -> SteelFormworkTotals:
        t = SteelFormworkTotals()
        for d in designs:
            for c in d.components:
                if c.kind == "waler":
                    lm = (c.length_mm or 0.0) * c.count / 1000.0
                    t.waler_lm += lm
                elif c.kind == "soldier":
                    t.soldier_pairs_count += max(1, c.count // 2)
                elif c.kind == "tie_rod":
                    t.tie_rods_count += c.count
                    t.tie_rod_lm += (c.length_mm or 0.0) * c.count / 1000.0
                elif c.kind == "wing_nut":
                    t.wing_nuts_count += c.count
                elif c.kind == "scaffold_unit":
                    t.scaffolding_units += c.count
            if d.rental_period_days:
                t.rental_period_days_max = max(t.rental_period_days_max, d.rental_period_days)
        t.waler_lm = round(t.waler_lm, 2)
        t.tie_rod_lm = round(t.tie_rod_lm, 2)
        return t

    # ------------------------------------------------------------------ #
    def _vertical_notes(self, pressure: float, waler_spacing: float,
                       ties_per_face: int, area_m2: float) -> list[str]:
        notes: list[str] = []
        if pressure >= 80.0:
            notes.append("concrete pressure exceeds 80 kPa — reduce pour rate")
        if waler_spacing < 400:
            notes.append("waler spacing tight — consider higher-capacity tie rods")
        if ties_per_face > 50:
            notes.append("high tie count — verify staged pours")
        return notes

    def _horizontal_notes(self, L: float, w: float, depth: float,
                          scaffold_units: int) -> list[str]:
        notes: list[str] = []
        if depth > 600:
            notes.append("deep member — reduce prop spacing")
        if scaffold_units > 100:
            notes.append("high scaffolding demand — consider gang-form rental")
        return notes
