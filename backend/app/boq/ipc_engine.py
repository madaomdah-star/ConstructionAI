"""Interim Payment Certificate (IPC) engine.

Builds a contractor payment certificate from a BOQ plus executed quantities.
Executed quantities may be supplied per BOQ item; anything omitted defaults
to zero. Retention, advance recovery and previous certification are applied
to produce the net payable amount.
"""

from __future__ import annotations

from datetime import date

from app.core.logging import get_logger
from app.schemas.boq import BOQ, IPCLine, PaymentCertificate, VariationLine

logger = get_logger(__name__)


class IPCEngine:
    """Produces interim payment certificates from a BOQ and executed data."""

    def generate(
        self,
        boq: BOQ,
        *,
        certificate_number: int,
        period_start: date,
        period_end: date,
        executed: dict[str, float] | None = None,
        previous_executed: dict[str, float] | None = None,
        variations: list[VariationLine] | None = None,
        contractor: str | None = None,
        currency: str = "EGP",
        retention_percent: float = 5.0,
        advance_recovery_percent: float = 0.0,
        prev_certified_amount: float = 0.0,
    ) -> PaymentCertificate:
        executed = executed or {}
        previous_executed = previous_executed or {}
        lines: list[IPCLine] = []

        for row in boq.rows:
            this_qty = float(executed.get(row.item_code, 0.0))
            prev_qty = float(previous_executed.get(row.item_code, 0.0))
            cumulative = prev_qty + this_qty
            this_amount = round(this_qty * row.unit_rate, 2)
            cumulative_amount = round(cumulative * row.unit_rate, 2)
            lines.append(IPCLine(
                boq_item_code=row.item_code,
                description=row.description,
                unit=row.unit,
                boq_quantity=row.quantity,
                previous_executed=prev_qty,
                this_executed=this_qty,
                cumulative_executed=round(cumulative, 3),
                unit_rate=row.unit_rate,
                this_amount=this_amount,
                cumulative_amount=cumulative_amount,
            ))

        cert = PaymentCertificate(
            job_id=boq.job_id,
            certificate_number=certificate_number,
            period_start=period_start,
            period_end=period_end,
            contractor=contractor,
            currency=currency,
            lines=lines,
            variations=variations or [],
            retention_percent=retention_percent,
            advance_recovery_percent=advance_recovery_percent,
            prev_certified_amount=prev_certified_amount,
        )
        logger.info(
            "IPC #%d for job %s: work this period %.2f, net payable %.2f",
            certificate_number, boq.job_id, cert.total_work_this_period, cert.net_payable,
        )
        return cert
