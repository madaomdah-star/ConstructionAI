"""Tests for the BBS engine."""

from __future__ import annotations

import math

from app.core.config import Settings
from app.schemas.enums import BendShape, MemberType, SteelGrade
from app.schemas.reinforcement import DetectedMember, ReinforcementSpec
from app.services.bbs_engine import (
    BBSEngine,
    bend_deduction,
    hook_allowance,
    lap_length,
    unit_weight_kg_per_m,
)


def _settings(tmp_path) -> Settings:
    return Settings(storage_root=str(tmp_path), default_concrete_cover_mm=40.0)


def test_unit_weight_formula() -> None:
    assert unit_weight_kg_per_m(16) == round((16**2) / 162.0, 4)


def test_straight_bar_with_explicit_length(tmp_path) -> None:
    spec = ReinforcementSpec(
        raw_text="4T16 L=3000", diameter_mm=16, count=4, length_mm=3000, bend_shape=BendShape.STRAIGHT
    )
    schedule, unresolved = BBSEngine(_settings(tmp_path)).generate("job1", [spec], [])

    assert unresolved == []
    item = schedule.items[0]
    assert item.cutting_length_mm == 3000
    assert item.quantity == 4
    assert item.total_length_m == 12.0
    assert item.total_weight_kg == round(unit_weight_kg_per_m(16) * 12.0, 3)


def test_l_bend_deducts_one_bend(tmp_path) -> None:
    spec = ReinforcementSpec(
        raw_text="2T16 L=3000", diameter_mm=16, count=2, length_mm=3000, bend_shape=BendShape.L_BEND
    )
    schedule, _ = BBSEngine(_settings(tmp_path)).generate("job1", [spec], [])
    expected = 3000 - bend_deduction(16)
    assert schedule.items[0].cutting_length_mm == round(expected, 1)


def test_lap_adds_lap_length(tmp_path) -> None:
    spec = ReinforcementSpec(
        raw_text="2T16 L=3000 LAP", diameter_mm=16, count=2, length_mm=3000, is_lap=True
    )
    schedule, _ = BBSEngine(_settings(tmp_path)).generate("job1", [spec], [])
    expected = 3000 + lap_length(16)
    assert schedule.items[0].cutting_length_mm == round(expected, 1)


def test_closed_link_perimeter_from_member_cross_section(tmp_path) -> None:
    member = DetectedMember(
        member_id="M1",
        member_type=MemberType.BEAM,
        label="B1",
        width_mm=300.0,
        depth_mm=500.0,
        span_length_mm=1500.0,
    )
    spec = ReinforcementSpec(
        raw_text="T8-150 LINK",
        diameter_mm=8,
        spacing_mm=150,
        bend_shape=BendShape.CLOSED_LINK,
        member_id="M1",
    )
    schedule, unresolved = BBSEngine(_settings(tmp_path)).generate("job1", [spec], [member])

    assert unresolved == []
    cover = 40.0
    a = 500.0 - 2 * cover
    b = 300.0 - 2 * cover
    expected_length = 2 * (a + b) - 4 * bend_deduction(8) + 2 * hook_allowance(8)
    item = schedule.items[0]
    assert item.cutting_length_mm == round(expected_length, 1)
    assert item.shape_code == "51"
    expected_quantity = int(math.floor(1500.0 / 150.0)) + 1
    assert item.quantity == expected_quantity


def test_spec_without_length_or_member_is_unresolved(tmp_path) -> None:
    spec = ReinforcementSpec(raw_text="4T16", diameter_mm=16, count=4)
    schedule, unresolved = BBSEngine(_settings(tmp_path)).generate("job1", [spec], [])

    assert schedule.items == []
    assert len(unresolved) == 1
    assert "cutting length" in unresolved[0].reason


def test_spec_with_length_but_no_quantity_is_unresolved(tmp_path) -> None:
    spec = ReinforcementSpec(raw_text="T16 L=3000", diameter_mm=16, length_mm=3000)
    schedule, unresolved = BBSEngine(_settings(tmp_path)).generate("job1", [spec], [])

    assert schedule.items == []
    assert len(unresolved) == 1
    assert "quantity" in unresolved[0].reason


def test_spacing_based_quantity_from_member_span(tmp_path) -> None:
    member = DetectedMember(
        member_id="M1", member_type=MemberType.SLAB, label="S1", span_length_mm=1000.0
    )
    spec = ReinforcementSpec(raw_text="T12-200", diameter_mm=12, spacing_mm=200, member_id="M1", length_mm=1000)
    schedule, unresolved = BBSEngine(_settings(tmp_path)).generate("job1", [spec], [member])

    assert unresolved == []
    assert schedule.items[0].quantity == int(math.floor(1000.0 / 200.0)) + 1


def test_schedule_totals_aggregate_items(tmp_path) -> None:
    spec1 = ReinforcementSpec(
        raw_text="4T16 L=3000", diameter_mm=16, count=4, length_mm=3000, grade=SteelGrade.HIGH
    )
    spec2 = ReinforcementSpec(
        raw_text="2T20 L=2000", diameter_mm=20, count=2, length_mm=2000, grade=SteelGrade.HIGH
    )
    schedule, _ = BBSEngine(_settings(tmp_path)).generate("job1", [spec1, spec2], [])

    assert schedule.bar_count == 6
    assert schedule.total_weight_kg == round(sum(i.total_weight_kg for i in schedule.items), 3)
    weights = schedule.weight_by_diameter()
    assert "T16" in weights and "T20" in weights
