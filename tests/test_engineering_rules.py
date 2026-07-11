"""Tests for the engineering validation rules engine."""

from __future__ import annotations

from app.core.config import Settings
from app.schemas.enums import MemberType, Severity
from app.schemas.reinforcement import DetectedMember, ReinforcementSpec
from app.services.engineering_rules import EngineeringRulesEngine


def _settings(tmp_path) -> Settings:
    return Settings(storage_root=str(tmp_path), default_concrete_cover_mm=40.0)


def test_non_standard_diameter_warns(tmp_path) -> None:
    spec = ReinforcementSpec(raw_text="5T14-200", diameter_mm=14, count=5)
    findings = EngineeringRulesEngine(_settings(tmp_path)).validate([spec], [])
    assert any(f.code == "non_standard_diameter" for f in findings)


def test_impossible_bar_count_errors(tmp_path) -> None:
    spec = ReinforcementSpec(raw_text="0T16", diameter_mm=16, count=0)
    findings = EngineeringRulesEngine(_settings(tmp_path)).validate([spec], [])
    assert any(f.code == "impossible_bar_count" and f.severity == Severity.ERROR for f in findings)


def test_impossible_spacing_errors(tmp_path) -> None:
    spec = ReinforcementSpec(raw_text="T16-20", diameter_mm=16, spacing_mm=20)
    findings = EngineeringRulesEngine(_settings(tmp_path)).validate([spec], [])
    assert any(f.code == "impossible_spacing" and f.severity == Severity.ERROR for f in findings)


def test_inconsistent_spacing_across_same_member_warns(tmp_path) -> None:
    a = ReinforcementSpec(raw_text="T16-100", diameter_mm=16, spacing_mm=100, member_id="M1")
    b = ReinforcementSpec(raw_text="T16-300", diameter_mm=16, spacing_mm=300, member_id="M1")
    findings = EngineeringRulesEngine(_settings(tmp_path)).validate([a, b], [])
    assert any(f.code == "inconsistent_spacing" for f in findings)


def test_bar_length_exceeding_stock_without_lap_warns(tmp_path) -> None:
    spec = ReinforcementSpec(raw_text="T16 L=15000", diameter_mm=16, length_mm=15000, is_lap=False)
    findings = EngineeringRulesEngine(_settings(tmp_path)).validate([spec], [])
    assert any(f.code == "length_exceeds_stock_no_lap" for f in findings)


def test_lap_length_below_minimum_errors(tmp_path) -> None:
    # 40 x 16 = 640mm minimum tension lap; 300mm total length is far too short.
    spec = ReinforcementSpec(raw_text="T16 L=300 LAP", diameter_mm=16, length_mm=300, is_lap=True)
    findings = EngineeringRulesEngine(_settings(tmp_path)).validate([spec], [])
    assert any(f.code == "lap_length_below_minimum" and f.severity == Severity.ERROR for f in findings)


def test_insufficient_cover_clearance_errors(tmp_path) -> None:
    member = DetectedMember(
        member_id="M1", member_type=MemberType.COLUMN, label="C1", width_mm=50.0, depth_mm=50.0
    )
    # cover=40mm each face -> usable width = 50 - 80 = -30mm, cannot fit any bar.
    spec = ReinforcementSpec(raw_text="4T20", diameter_mm=20, member_id="M1", count=4)
    findings = EngineeringRulesEngine(_settings(tmp_path)).validate([spec], [member])
    assert any(f.code == "insufficient_cover_clearance" and f.severity == Severity.ERROR for f in findings)


def test_valid_reinforcement_produces_no_findings(tmp_path) -> None:
    member = DetectedMember(
        member_id="M1", member_type=MemberType.BEAM, label="B1", width_mm=400.0, depth_mm=600.0, span_length_mm=6000.0
    )
    spec = ReinforcementSpec(raw_text="4T20", diameter_mm=20, count=4, member_id="M1")
    findings = EngineeringRulesEngine(_settings(tmp_path)).validate([spec], [member])
    assert findings == []
