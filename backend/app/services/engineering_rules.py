"""Engineering validation rules.

Applies structural-detailing checks to extracted reinforcement — not OCR
confidence heuristics, but rules an engineer would actually apply: spacing
consistency, cover clearance, bar/lap length sanity, and physically
impossible reinforcement. Every constant below is a documented, deliberately
conservative simplification (see inline notes); this is the layer to refine
against a specific design code (BS 8110/EN 1992/ACI 318, etc.).
"""

from __future__ import annotations

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.schemas.enums import MemberType, Severity
from app.schemas.reinforcement import DetectedMember, ReinforcementSpec
from app.schemas.report import Finding

logger = get_logger(__name__)

# Bars smaller/larger than this are non-standard for structural concrete work.
STANDARD_DIAMETERS_MM = {6, 8, 10, 12, 16, 20, 25, 32, 40, 50}

# Typical serviceable spacing range for slab/beam/wall reinforcement (mm c/c).
_SPACING_MIN_MM = 50.0
_SPACING_MAX_MM = 400.0

# Standard mill stock length for straight bars before a lap splice is required.
_MAX_STOCK_LENGTH_MM = 12000.0

# Simplified tension lap length assumption: 40 x bar diameter (normal-strength
# concrete, deformed bars) — see bbs_engine module docstring for the same
# constant used when computing cutting lengths.
_TENSION_LAP_FACTOR = 40.0

# A spacing tighter than 2x the bar diameter cannot physically be placed.
_MIN_PHYSICAL_SPACING_FACTOR = 2.0


class EngineeringRulesEngine:
    """Runs structural-detailing validation over extracted reinforcement."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def validate(
        self, specs: list[ReinforcementSpec], members: list[DetectedMember]
    ) -> list[Finding]:
        members_by_id = {m.member_id: m for m in members if m.member_id}
        findings: list[Finding] = []

        findings.extend(self._check_impossible_reinforcement(specs))
        findings.extend(self._check_bar_lengths(specs))
        findings.extend(self._check_lap_lengths(specs))
        findings.extend(self._check_cover(specs, members_by_id))
        findings.extend(self._check_spacing_consistency(specs))

        logger.info("Engineering validation produced %d finding(s)", len(findings))
        return findings

    # ------------------------------------------------------------------ #
    # Impossible / non-standard reinforcement
    # ------------------------------------------------------------------ #
    @staticmethod
    def _check_impossible_reinforcement(specs: list[ReinforcementSpec]) -> list[Finding]:
        findings: list[Finding] = []
        for spec in specs:
            if int(spec.diameter_mm) not in STANDARD_DIAMETERS_MM:
                findings.append(
                    Finding(
                        severity=Severity.WARNING,
                        code="non_standard_diameter",
                        message=f"Bar diameter {spec.diameter_mm:g}mm is not a standard structural size.",
                        member_id=spec.member_id,
                        bar_mark=spec.bar_mark,
                    )
                )
            if spec.count is not None and spec.count <= 0:
                findings.append(
                    Finding(
                        severity=Severity.ERROR,
                        code="impossible_bar_count",
                        message=f"Bar count {spec.count} is not physically possible.",
                        member_id=spec.member_id,
                        bar_mark=spec.bar_mark,
                    )
                )
            if spec.spacing_mm is not None:
                min_physical = spec.diameter_mm * _MIN_PHYSICAL_SPACING_FACTOR
                if spec.spacing_mm < min_physical:
                    findings.append(
                        Finding(
                            severity=Severity.ERROR,
                            code="impossible_spacing",
                            message=(
                                f"Spacing {spec.spacing_mm:g}mm is tighter than the minimum "
                                f"physically placeable spacing ({min_physical:g}mm) for a "
                                f"{spec.diameter_mm:g}mm bar."
                            ),
                            member_id=spec.member_id,
                            bar_mark=spec.bar_mark,
                        )
                    )
        return findings

    # ------------------------------------------------------------------ #
    # Spacing consistency
    # ------------------------------------------------------------------ #
    @staticmethod
    def _check_spacing_consistency(specs: list[ReinforcementSpec]) -> list[Finding]:
        findings: list[Finding] = []
        groups: dict[tuple[str | None, float, str], list[ReinforcementSpec]] = {}
        for spec in specs:
            if spec.spacing_mm is None or spec.member_id is None:
                continue
            key = (spec.member_id, spec.diameter_mm, spec.grade.value)
            groups.setdefault(key, []).append(spec)

        for (member_id, diameter, grade), group in groups.items():
            spacings = [s.spacing_mm for s in group if s.spacing_mm is not None]
            if len(spacings) < 2:
                continue
            if max(spacings) - min(spacings) > 0.2 * min(spacings):
                findings.append(
                    Finding(
                        severity=Severity.WARNING,
                        code="inconsistent_spacing",
                        message=(
                            f"Member reports inconsistent spacings for {grade}{diameter:g}mm bars: "
                            f"{sorted(set(spacings))}."
                        ),
                        member_id=member_id,
                    )
                )

            out_of_range = [s for s in spacings if not (_SPACING_MIN_MM <= s <= _SPACING_MAX_MM)]
            for spacing in out_of_range:
                findings.append(
                    Finding(
                        severity=Severity.WARNING,
                        code="unusual_spacing",
                        message=f"Spacing {spacing:g}mm is outside the typical {_SPACING_MIN_MM:g}-{_SPACING_MAX_MM:g}mm range.",
                        member_id=member_id,
                    )
                )
        return findings

    # ------------------------------------------------------------------ #
    # Bar / lap length sanity
    # ------------------------------------------------------------------ #
    @staticmethod
    def _check_bar_lengths(specs: list[ReinforcementSpec]) -> list[Finding]:
        findings: list[Finding] = []
        for spec in specs:
            if spec.length_mm is None:
                continue
            if spec.length_mm <= 0:
                findings.append(
                    Finding(
                        severity=Severity.ERROR,
                        code="invalid_bar_length",
                        message=f"Bar length {spec.length_mm:g}mm is not valid.",
                        member_id=spec.member_id,
                        bar_mark=spec.bar_mark,
                    )
                )
            elif spec.length_mm > _MAX_STOCK_LENGTH_MM and not spec.is_lap:
                findings.append(
                    Finding(
                        severity=Severity.WARNING,
                        code="length_exceeds_stock_no_lap",
                        message=(
                            f"Bar length {spec.length_mm:g}mm exceeds standard stock length "
                            f"({_MAX_STOCK_LENGTH_MM:g}mm) but no lap splice is indicated."
                        ),
                        member_id=spec.member_id,
                        bar_mark=spec.bar_mark,
                    )
                )
        return findings

    @staticmethod
    def _check_lap_lengths(specs: list[ReinforcementSpec]) -> list[Finding]:
        findings: list[Finding] = []
        for spec in specs:
            if not spec.is_lap or spec.length_mm is None:
                continue
            expected_min = _TENSION_LAP_FACTOR * spec.diameter_mm
            if spec.length_mm < expected_min:
                findings.append(
                    Finding(
                        severity=Severity.ERROR,
                        code="lap_length_below_minimum",
                        message=(
                            f"Lap length implied by {spec.length_mm:g}mm is below the minimum "
                            f"tension lap of {expected_min:g}mm ({_TENSION_LAP_FACTOR:g}xØ)."
                        ),
                        member_id=spec.member_id,
                        bar_mark=spec.bar_mark,
                    )
                )
        return findings

    # ------------------------------------------------------------------ #
    # Cover
    # ------------------------------------------------------------------ #
    def _check_cover(
        self, specs: list[ReinforcementSpec], members_by_id: dict[str, DetectedMember]
    ) -> list[Finding]:
        findings: list[Finding] = []
        cover = self.settings.default_concrete_cover_mm
        for spec in specs:
            member = members_by_id.get(spec.member_id) if spec.member_id else None
            if member is None or member.width_mm is None:
                continue
            if member.member_type not in (MemberType.BEAM, MemberType.COLUMN, MemberType.WALL):
                continue
            usable_width = member.width_mm - 2 * cover
            if usable_width <= spec.diameter_mm:
                findings.append(
                    Finding(
                        severity=Severity.ERROR,
                        code="insufficient_cover_clearance",
                        message=(
                            f"Member '{member.label}' cross-section ({member.width_mm:g}mm) cannot "
                            f"accommodate a {spec.diameter_mm:g}mm bar with {cover:g}mm cover on each face."
                        ),
                        member_id=member.member_id,
                        bar_mark=spec.bar_mark,
                    )
                )
        return findings
