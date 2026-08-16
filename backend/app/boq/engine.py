"""Bill of Quantities (BOQ) engine.

Aggregates every measured category produced by the platform — concrete,
reinforcement, wood formwork, steel formwork — into priced BOQ rows using
project unit rates from :class:`Settings`. Rows carry a category and (where
known) a member reference so downstream reporting can group flexibly.
"""

from __future__ import annotations

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.schemas.bbs import BarBendingSchedule
from app.schemas.boq import BOQ, BOQRow
from app.schemas.enums import MemberType
from app.schemas.formwork import FormworkTakeoff
from app.schemas.steel_formwork import SteelFormworkTakeoff

logger = get_logger(__name__)


class BOQEngine:
    """Produces a priced bill of quantities for a job."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def generate(
        self,
        job_id: str,
        *,
        bbs: BarBendingSchedule | None = None,
        formwork: FormworkTakeoff | None = None,
        steel_formwork: SteelFormworkTakeoff | None = None,
    ) -> BOQ:
        rows: list[BOQRow] = []
        rows += self._concrete_rows(formwork)
        rows += self._reinforcement_rows(bbs)
        rows += self._wood_formwork_rows(formwork)
        rows += self._steel_formwork_rows(steel_formwork)

        for r in rows:
            if r.amount == 0.0:
                r.amount = round(r.quantity * r.unit_rate, 2)

        boq = BOQ(job_id=job_id, rows=rows)
        logger.info("BOQ generated for job %s: %d rows, grand total %.2f",
                    job_id, len(rows), boq.grand_total)
        return boq

    # ------------------------------------------------------------------ #
    def _concrete_rows(self, formwork: FormworkTakeoff | None) -> list[BOQRow]:
        if not formwork:
            return []
        rows: list[BOQRow] = []
        by_type: dict[MemberType, float] = {}
        for m in formwork.members:
            if m.concrete_volume_m3:
                by_type[m.member_type] = by_type.get(m.member_type, 0.0) + m.concrete_volume_m3
        for i, (mtype, vol) in enumerate(sorted(by_type.items(), key=lambda x: x[0].value), start=1):
            rows.append(BOQRow(
                item_code=f"C-{i:02d}",
                description=f"Reinforced concrete — {mtype.value}",
                unit="m3",
                quantity=round(vol, 3),
                unit_rate=self.settings.boq_rate_concrete_m3,
                category="concrete",
                member_type=mtype,
            ))
        return rows

    def _reinforcement_rows(self, bbs: BarBendingSchedule | None) -> list[BOQRow]:
        if not bbs or not bbs.items:
            return []
        rows: list[BOQRow] = []
        by_dia = bbs.weight_by_diameter()
        for i, (key, kg) in enumerate(sorted(by_dia.items()), start=1):
            rows.append(BOQRow(
                item_code=f"R-{i:02d}",
                description=f"Reinforcement steel {key}",
                unit="kg",
                quantity=round(kg, 2),
                unit_rate=self.settings.boq_rate_rebar_kg,
                category="reinforcement",
            ))
        return rows

    def _wood_formwork_rows(self, formwork: FormworkTakeoff | None) -> list[BOQRow]:
        if not formwork:
            return []
        t = formwork.totals
        rows: list[BOQRow] = []
        if t.contact_area_m2:
            rows.append(BOQRow(
                item_code="F-01",
                description="Wood formwork — contact area",
                unit="m2",
                quantity=round(t.contact_area_m2, 2),
                unit_rate=self.settings.boq_rate_formwork_wood_m2,
                category="formwork",
            ))
        if t.plywood_sheets:
            rows.append(BOQRow(
                item_code="F-02",
                description="Plywood sheets (1220x2440)",
                unit="No",
                quantity=round(t.plywood_sheets, 2),
                unit_rate=self.settings.boq_rate_plywood_sheet,
                category="formwork",
            ))
        if t.timber_h20_lm:
            rows.append(BOQRow(
                item_code="F-03",
                description="H20 timber beams",
                unit="lm",
                quantity=round(t.timber_h20_lm, 2),
                unit_rate=self.settings.boq_rate_h20_lm,
                category="formwork",
            ))
        if t.props_count:
            rows.append(BOQRow(
                item_code="F-04",
                description="Adjustable props",
                unit="No",
                quantity=t.props_count,
                unit_rate=self.settings.boq_rate_prop_unit,
                category="formwork",
            ))
        return rows

    def _steel_formwork_rows(self, steel: SteelFormworkTakeoff | None) -> list[BOQRow]:
        if not steel:
            return []
        t = steel.totals
        rows: list[BOQRow] = []
        if t.waler_lm:
            rows.append(BOQRow(
                item_code="SF-01",
                description="Steel walers",
                unit="lm",
                quantity=round(t.waler_lm, 2),
                unit_rate=self.settings.boq_rate_waler_lm,
                category="formwork",
            ))
        if t.tie_rod_lm:
            rows.append(BOQRow(
                item_code="SF-02",
                description="Tie rods",
                unit="lm",
                quantity=round(t.tie_rod_lm, 2),
                unit_rate=self.settings.boq_rate_tie_rod_lm,
                category="formwork",
            ))
        if t.wing_nuts_count:
            rows.append(BOQRow(
                item_code="SF-03",
                description="Wing nuts",
                unit="No",
                quantity=t.wing_nuts_count,
                unit_rate=self.settings.boq_rate_wing_nut_unit,
                category="formwork",
            ))
        if t.scaffolding_units:
            days = max(1, t.rental_period_days_max)
            rows.append(BOQRow(
                item_code="SF-04",
                description=f"Scaffolding units (rental {days} days)",
                unit="unit-day",
                quantity=t.scaffolding_units * days,
                unit_rate=self.settings.boq_rate_scaffold_unit_day,
                category="formwork",
            ))
        return rows
