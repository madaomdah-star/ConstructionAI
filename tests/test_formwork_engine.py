"""Tests for the wood and steel formwork engines."""

from __future__ import annotations

from app.core.config import Settings
from app.formwork.engine import FormworkEngine
from app.formwork.steel_engine import SteelFormworkEngine
from app.formwork.wood_engine import WoodFormworkEngine
from app.schemas.enums import MemberType
from app.schemas.reinforcement import DetectedMember


def _settings(tmp_path) -> Settings:
    return Settings(storage_root=str(tmp_path))


def _beam() -> DetectedMember:
    return DetectedMember(member_id="b1", member_type=MemberType.BEAM, label="B1",
                          span_length_mm=5000, width_mm=300, depth_mm=600)


def _wall() -> DetectedMember:
    return DetectedMember(member_id="w1", member_type=MemberType.WALL, label="W1",
                          span_length_mm=6000, width_mm=200, depth_mm=3000)


def _slab() -> DetectedMember:
    return DetectedMember(member_id="s1", member_type=MemberType.SLAB, label="S1",
                          span_length_mm=6000, width_mm=4000, depth_mm=200)


def test_wood_beam_surfaces_and_takeoff(tmp_path) -> None:
    engine = WoodFormworkEngine(_settings(tmp_path))
    takeoff = engine.generate("j", [_beam()])

    assert len(takeoff.members) == 1
    m = takeoff.members[0]
    # beam: soffit(5000x300) + 2 sides(5000x600)
    assert m.contact_area_m2 > 0
    assert m.plywood_sheets and m.plywood_sheets > 0
    assert m.concrete_volume_m3 == round(5000 * 300 * 600 / 1e9, 3)


def test_wood_totals_aggregate(tmp_path) -> None:
    engine = WoodFormworkEngine(_settings(tmp_path))
    takeoff = engine.generate("j", [_beam(), _slab()])
    t = takeoff.totals
    assert t.contact_area_m2 > 0
    assert t.plywood_sheets > 0
    assert t.props_count > 0  # slab + beam soffit need props


def test_slab_has_props_wall_has_none(tmp_path) -> None:
    engine = WoodFormworkEngine(_settings(tmp_path))
    slab_takeoff = engine.generate("j", [_slab()])
    wall_takeoff = engine.generate("j", [_wall()])
    assert slab_takeoff.members[0].props_count > 0
    assert wall_takeoff.members[0].props_count == 0


def test_steel_wall_design_produces_ties(tmp_path) -> None:
    engine = SteelFormworkEngine(_settings(tmp_path))
    takeoff = engine.generate("j", [_wall()])
    d = takeoff.members[0]
    assert d.concrete_pressure_kpa and d.concrete_pressure_kpa > 0
    assert takeoff.totals.tie_rods_count > 0
    assert takeoff.totals.wing_nuts_count > 0
    assert all(isinstance(c.passed, bool) for c in d.design_checks)


def test_steel_horizontal_uses_scaffolding(tmp_path) -> None:
    engine = SteelFormworkEngine(_settings(tmp_path))
    takeoff = engine.generate("j", [_slab()])
    assert takeoff.totals.scaffolding_units > 0
    assert takeoff.members[0].concrete_pressure_kpa is None


def test_facade_returns_both(tmp_path) -> None:
    wood, steel = FormworkEngine(_settings(tmp_path)).run("j", [_beam(), _wall()])
    assert wood.job_id == "j"
    assert steel.job_id == "j"
    assert wood.totals.contact_area_m2 > 0
    assert steel.totals.tie_rods_count > 0


def test_waler_spacing_respects_max(tmp_path) -> None:
    s = _settings(tmp_path)
    engine = SteelFormworkEngine(s)
    spacing = engine._waler_spacing_for_pressure(1.0)  # very low pressure
    assert spacing <= s.steel_waler_max_spacing_mm
