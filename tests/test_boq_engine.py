"""Tests for the BOQ and IPC engines."""

from __future__ import annotations

from datetime import date

from app.boq.engine import BOQEngine
from app.boq.ipc_engine import IPCEngine
from app.core.config import Settings
from app.formwork.engine import FormworkEngine
from app.schemas.bbs import BarBendingSchedule, BBSItem
from app.schemas.boq import VariationLine
from app.schemas.enums import MemberType
from app.schemas.reinforcement import DetectedMember


def _settings(tmp_path) -> Settings:
    return Settings(storage_root=str(tmp_path))


def _members() -> list[DetectedMember]:
    return [
        DetectedMember(member_id="b1", member_type=MemberType.BEAM, label="B1",
                       span_length_mm=5000, width_mm=300, depth_mm=600),
        DetectedMember(member_id="w1", member_type=MemberType.WALL, label="W1",
                       span_length_mm=6000, width_mm=200, depth_mm=3000),
    ]


def _bbs() -> BarBendingSchedule:
    return BarBendingSchedule(job_id="j", items=[
        BBSItem(bar_mark="B1-01", member="B1", member_type="beam", diameter_mm=16,
                shape_code="00", steel_grade="T", cutting_length_mm=5000, quantity=4,
                total_length_m=20.0, unit_weight_kg_per_m=1.58, total_weight_kg=31.6),
    ])


def test_boq_has_all_categories(tmp_path) -> None:
    s = _settings(tmp_path)
    wood, steel = FormworkEngine(s).run("j", _members())
    boq = BOQEngine(s).generate("j", bbs=_bbs(), formwork=wood, steel_formwork=steel)
    cats = {r.category for r in boq.rows}
    assert "concrete" in cats
    assert "reinforcement" in cats
    assert "formwork" in cats
    assert boq.grand_total > 0


def test_boq_amount_is_qty_times_rate(tmp_path) -> None:
    s = _settings(tmp_path)
    boq = BOQEngine(s).generate("j", bbs=_bbs())
    for r in boq.rows:
        assert r.amount == round(r.quantity * r.unit_rate, 2)


def test_ipc_net_payable_applies_retention(tmp_path) -> None:
    s = _settings(tmp_path)
    boq = BOQEngine(s).generate("j", bbs=_bbs())
    executed = {r.item_code: r.quantity for r in boq.rows}
    cert = IPCEngine().generate(
        boq, certificate_number=1,
        period_start=date(2026, 1, 1), period_end=date(2026, 1, 31),
        executed=executed, retention_percent=5.0,
    )
    assert cert.gross_work_done > 0
    expected_ret = round(cert.total_work_this_period * 0.05, 2)
    assert cert.retention_amount == expected_ret
    assert cert.net_payable == round(cert.total_work_this_period - expected_ret, 2)


def test_ipc_with_variations(tmp_path) -> None:
    s = _settings(tmp_path)
    boq = BOQEngine(s).generate("j", bbs=_bbs())
    var = VariationLine(code="V-01", description="extra", unit="m3",
                        quantity=2, unit_rate=1000, amount=2000)
    cert = IPCEngine().generate(
        boq, certificate_number=2,
        period_start=date(2026, 2, 1), period_end=date(2026, 2, 28),
        variations=[var],
    )
    assert cert.variation_total == 2000
    assert cert.total_work_this_period == round(cert.gross_work_done + 2000, 2)
