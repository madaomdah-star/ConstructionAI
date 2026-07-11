"""Report generation.

Builds the human-facing analysis reports from pipeline output: quantity
takeoff, reinforcement summary, concrete summary, warnings, missing
information, and an aggregate confidence score.
"""

from __future__ import annotations

from app.core.logging import get_logger
from app.schemas.bbs import BarBendingSchedule
from app.schemas.reinforcement import DetectedMember, ReinforcementSpec
from app.schemas.report import (
    AnalysisReport,
    ConcreteSummaryRow,
    Finding,
    MissingInformation,
    QuantityTakeoff,
    ReinforcementSummaryRow,
)
from app.services.bbs_engine import UnresolvedSpec

logger = get_logger(__name__)


class ReportEngine:
    """Assembles :class:`AnalysisReport` from pipeline artefacts."""

    def build(
        self,
        job_id: str,
        schedule: BarBendingSchedule,
        unresolved: list[UnresolvedSpec],
        members: list[DetectedMember],
        specs: list[ReinforcementSpec],
        rule_findings: list[Finding],
        geometry_findings: list[Finding],
    ) -> AnalysisReport:
        takeoff = self._quantity_takeoff(schedule)
        reinforcement_summary = self._reinforcement_summary(schedule)
        concrete_summary = self._concrete_summary(members)
        warnings = rule_findings + geometry_findings
        missing = self._missing_information(unresolved, members, specs)
        confidence = self._confidence_score(specs, warnings, unresolved)

        report = AnalysisReport(
            job_id=job_id,
            quantity_takeoff=takeoff,
            reinforcement_summary=reinforcement_summary,
            concrete_summary=concrete_summary,
            warnings=warnings,
            missing_information=missing,
            confidence_score=confidence,
        )
        logger.info(
            "Report built for job %s: %d warning(s), %d missing-info item(s), confidence=%.2f",
            job_id,
            len(warnings),
            len(missing),
            confidence,
        )
        return report

    # ------------------------------------------------------------------ #
    # Quantity takeoff
    # ------------------------------------------------------------------ #
    @staticmethod
    def _quantity_takeoff(schedule: BarBendingSchedule) -> QuantityTakeoff:
        return QuantityTakeoff(
            total_weight_kg=schedule.total_weight_kg,
            total_length_m=schedule.total_length_m,
            bar_count=schedule.bar_count,
            weight_by_diameter_kg=schedule.weight_by_diameter(),
        )

    # ------------------------------------------------------------------ #
    # Reinforcement summary — grouped by member + diameter
    # ------------------------------------------------------------------ #
    @staticmethod
    def _reinforcement_summary(schedule: BarBendingSchedule) -> list[ReinforcementSummaryRow]:
        groups: dict[tuple[str, str, float, str], list] = {}
        for item in schedule.items:
            key = (item.member, item.member_type, item.diameter_mm, item.steel_grade)
            groups.setdefault(key, []).append(item)

        rows: list[ReinforcementSummaryRow] = []
        for (member, member_type, diameter, grade), items in groups.items():
            rows.append(
                ReinforcementSummaryRow(
                    member=member,
                    member_type=member_type,
                    diameter_mm=diameter,
                    steel_grade=grade,
                    quantity=sum(i.quantity for i in items),
                    total_length_m=round(sum(i.total_length_m for i in items), 3),
                    total_weight_kg=round(sum(i.total_weight_kg for i in items), 3),
                )
            )
        return sorted(rows, key=lambda r: (r.member, r.diameter_mm))

    # ------------------------------------------------------------------ #
    # Concrete summary — best-effort volume from known member dimensions
    # ------------------------------------------------------------------ #
    @staticmethod
    def _concrete_summary(members: list[DetectedMember]) -> list[ConcreteSummaryRow]:
        rows: list[ConcreteSummaryRow] = []
        for member in members:
            if member.width_mm and member.depth_mm and member.span_length_mm:
                volume_m3 = round(
                    (member.width_mm / 1000.0) * (member.depth_mm / 1000.0) * (member.span_length_mm / 1000.0), 4
                )
                rows.append(
                    ConcreteSummaryRow(
                        member=member.label or member.member_id,
                        member_type=member.member_type.value,
                        width_mm=member.width_mm,
                        depth_mm=member.depth_mm,
                        length_mm=member.span_length_mm,
                        volume_m3=volume_m3,
                    )
                )
            else:
                rows.append(
                    ConcreteSummaryRow(
                        member=member.label or member.member_id,
                        member_type=member.member_type.value,
                        note="Insufficient geometry to estimate concrete volume.",
                    )
                )
        return rows

    # ------------------------------------------------------------------ #
    # Missing information
    # ------------------------------------------------------------------ #
    @staticmethod
    def _missing_information(
        unresolved: list[UnresolvedSpec], members: list[DetectedMember], specs: list[ReinforcementSpec]
    ) -> list[MissingInformation]:
        missing: list[MissingInformation] = []

        for item in unresolved:
            missing.append(
                MissingInformation(
                    subject=item.spec.bar_mark or item.spec.raw_text,
                    description=f"Could not schedule this bar group: {item.reason}.",
                    member_id=item.spec.member_id,
                )
            )

        for spec in specs:
            if spec.member_id is None:
                missing.append(
                    MissingInformation(
                        subject=spec.raw_text,
                        description="Reinforcement callout could not be linked to any detected member.",
                    )
                )

        for member in members:
            if member.bbox is None:
                missing.append(
                    MissingInformation(
                        subject=member.label or member.member_id,
                        description="Member outline geometry was not resolved from the drawing.",
                        member_id=member.member_id,
                    )
                )

        return missing

    # ------------------------------------------------------------------ #
    # Confidence score
    # ------------------------------------------------------------------ #
    @staticmethod
    def _confidence_score(
        specs: list[ReinforcementSpec], warnings: list[Finding], unresolved: list[UnresolvedSpec]
    ) -> float:
        if not specs:
            return 0.0

        avg_extraction_confidence = sum(s.confidence for s in specs) / len(specs)
        error_count = sum(1 for f in warnings if f.severity.value == "error")
        warning_count = sum(1 for f in warnings if f.severity.value == "warning")

        penalty = (error_count * 0.08) + (warning_count * 0.03) + (len(unresolved) * 0.05)
        score = avg_extraction_confidence - penalty
        return round(max(0.0, min(1.0, score)), 3)
