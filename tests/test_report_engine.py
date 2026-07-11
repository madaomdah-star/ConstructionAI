"""Tests for the report engine."""

from __future__ import annotations

from app.schemas.bbs import BarBendingSchedule, BBSItem
from app.schemas.enums import MemberType, Severity
from app.schemas.reinforcement import DetectedMember, ReinforcementSpec
from app.schemas.report import Finding
from app.services.bbs_engine import UnresolvedSpec
from app.services.report_engine import ReportEngine


def _item(**overrides) -> BBSItem:
    base = dict(
        bar_mark="BM-001",
        member="B1",
        member_type="beam",
        diameter_mm=16,
        shape_code="00",
        steel_grade="T",
        cutting_length_mm=3000,
        quantity=4,
        total_length_m=12.0,
        unit_weight_kg_per_m=1.58,
        total_weight_kg=18.96,
    )
    base.update(overrides)
    return BBSItem(**base)


def test_quantity_takeoff_matches_schedule_totals() -> None:
    schedule = BarBendingSchedule(job_id="j1", items=[_item()])
    report = ReportEngine().build("j1", schedule, [], [], [], [], [])

    assert report.quantity_takeoff.total_weight_kg == schedule.total_weight_kg
    assert report.quantity_takeoff.total_length_m == schedule.total_length_m
    assert report.quantity_takeoff.bar_count == schedule.bar_count


def test_reinforcement_summary_groups_by_member_and_diameter() -> None:
    schedule = BarBendingSchedule(
        job_id="j1", items=[_item(quantity=2, total_weight_kg=9.48), _item(quantity=2, total_weight_kg=9.48)]
    )
    report = ReportEngine().build("j1", schedule, [], [], [], [], [])

    assert len(report.reinforcement_summary) == 1
    row = report.reinforcement_summary[0]
    assert row.quantity == 4
    assert row.total_weight_kg == 18.96


def test_concrete_summary_flags_missing_dimensions() -> None:
    member = DetectedMember(member_id="M1", member_type=MemberType.SLAB, label="S1")
    report = ReportEngine().build("j1", BarBendingSchedule(job_id="j1"), [], [member], [], [], [])

    assert len(report.concrete_summary) == 1
    assert report.concrete_summary[0].volume_m3 is None
    assert report.concrete_summary[0].note is not None


def test_concrete_summary_computes_volume_when_known() -> None:
    member = DetectedMember(
        member_id="M1", member_type=MemberType.BEAM, label="B1", width_mm=300, depth_mm=500, span_length_mm=6000
    )
    report = ReportEngine().build("j1", BarBendingSchedule(job_id="j1"), [], [member], [], [], [])

    assert report.concrete_summary[0].volume_m3 == round(0.3 * 0.5 * 6.0, 4)


def test_missing_information_includes_unresolved_and_orphans() -> None:
    unresolved_spec = ReinforcementSpec(raw_text="4T16", diameter_mm=16, count=4)
    orphan_spec = ReinforcementSpec(raw_text="5T20-200", diameter_mm=20, spacing_mm=200, member_id=None)
    member = DetectedMember(member_id="M1", member_type=MemberType.SLAB, label="S1", bbox=None)

    report = ReportEngine().build(
        "j1",
        BarBendingSchedule(job_id="j1"),
        [UnresolvedSpec(spec=unresolved_spec, reason="cutting length could not be determined")],
        [member],
        [orphan_spec],
        [],
        [],
    )

    subjects = {m.subject for m in report.missing_information}
    assert "4T16" in subjects
    assert "5T20-200" in subjects
    assert "S1" in subjects


def test_confidence_score_drops_with_errors() -> None:
    spec = ReinforcementSpec(raw_text="4T16", diameter_mm=16, count=4, confidence=0.9)
    clean = ReportEngine().build("j1", BarBendingSchedule(job_id="j1"), [], [], [spec], [], [])

    error_finding = Finding(severity=Severity.ERROR, code="x", message="bad")
    with_errors = ReportEngine().build(
        "j1", BarBendingSchedule(job_id="j1"), [], [], [spec], [error_finding], []
    )

    assert with_errors.confidence_score < clean.confidence_score
    assert 0.0 <= with_errors.confidence_score <= 1.0


def test_confidence_score_zero_with_no_specs() -> None:
    report = ReportEngine().build("j1", BarBendingSchedule(job_id="j1"), [], [], [], [], [])
    assert report.confidence_score == 0.0
