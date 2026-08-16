"""Unified report engine — Excel (multi-sheet) and PDF exports.

Produces professional deliverables from the platform's engineering outputs:
- Formwork takeoff (wood + steel) workbook.
- BOQ workbook / PDF.
- Interim Payment Certificate (IPC) PDF.

Reuses openpyxl / reportlab (already project dependencies) so no new deps.
"""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core.logging import get_logger
from app.schemas.boq import BOQ, PaymentCertificate
from app.schemas.formwork import FormworkTakeoff
from app.schemas.steel_formwork import SteelFormworkTakeoff

logger = get_logger(__name__)

_HEADER_FILL = PatternFill(start_color="14273E", end_color="14273E", fill_type="solid")
_HEADER_FONT = Font(bold=True, color="FFFFFF")


def _write_sheet(ws, headers: list[str], rows: list[list]) -> None:
    for c, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=c, value=h)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = Alignment(horizontal="center")
    for r, row in enumerate(rows, start=2):
        for c, v in enumerate(row, start=1):
            ws.cell(row=r, column=c, value=v)
    for c, h in enumerate(headers, start=1):
        ws.column_dimensions[get_column_letter(c)].width = max(14, len(str(h)) + 2)


class ReportEngine:
    """Generates Excel/PDF deliverables for formwork, BOQ and IPC."""

    # ---------------------------------------------------------------- #
    # Formwork Excel
    # ---------------------------------------------------------------- #
    def formwork_excel(self, formwork: FormworkTakeoff,
                       steel: SteelFormworkTakeoff | None, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        wb = Workbook()

        ws = wb.active
        ws.title = "Wood Formwork"
        _write_sheet(ws,
                     ["Member", "Type", "Concrete (m3)", "Contact Area (m2)",
                      "Plywood (sheets)", "H20 (lm)", "Props", "Notes"],
                     [[m.member_label or m.member_id, m.member_type.value,
                       m.concrete_volume_m3, m.contact_area_m2, m.plywood_sheets,
                       m.timber_h20_lm, m.props_count, "; ".join(m.notes)]
                      for m in formwork.members])
        t = formwork.totals
        _write_sheet(wb.create_sheet("Wood Totals"),
                     ["Metric", "Value"],
                     [["Contact area (m2)", t.contact_area_m2],
                      ["Concrete (m3)", t.concrete_volume_m3],
                      ["Plywood sheets", t.plywood_sheets],
                      ["H20 timber (lm)", t.timber_h20_lm],
                      ["Props", t.props_count]])

        if steel:
            _write_sheet(wb.create_sheet("Steel Formwork"),
                         ["Member", "Type", "Pressure (kPa)", "Waler sp (mm)",
                          "Soldier sp (mm)", "Tie sp (mm)", "Rental (days)"],
                         [[d.member_label or d.member_id, d.member_type.value,
                           d.concrete_pressure_kpa, d.waler_spacing_mm,
                           d.soldier_spacing_mm, d.tie_rod_spacing_mm,
                           d.rental_period_days] for d in steel.members])
            st = steel.totals
            _write_sheet(wb.create_sheet("Steel Totals"),
                         ["Metric", "Value"],
                         [["Waler (lm)", st.waler_lm],
                          ["Tie rods", st.tie_rods_count],
                          ["Tie rod (lm)", st.tie_rod_lm],
                          ["Wing nuts", st.wing_nuts_count],
                          ["Scaffolding units", st.scaffolding_units],
                          ["Rental peak (days)", st.rental_period_days_max]])

        wb.save(destination)
        logger.info("Formwork Excel written -> %s", destination)
        return destination

    # ---------------------------------------------------------------- #
    # BOQ Excel + PDF
    # ---------------------------------------------------------------- #
    def boq_excel(self, boq: BOQ, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        wb = Workbook()
        ws = wb.active
        ws.title = "BOQ"
        rows = [[r.item_code, r.description, r.unit, r.quantity, r.unit_rate,
                 r.amount, r.category] for r in boq.rows]
        rows.append(["", "GRAND TOTAL", "", "", "", boq.grand_total, ""])
        _write_sheet(ws,
                     ["Item", "Description", "Unit", "Qty", "Rate", "Amount", "Category"],
                     rows)
        wb.save(destination)
        logger.info("BOQ Excel written -> %s", destination)
        return destination

    def boq_pdf(self, boq: BOQ, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        doc = SimpleDocTemplate(str(destination), pagesize=landscape(A4),
                                topMargin=15 * mm, bottomMargin=15 * mm)
        styles = getSampleStyleSheet()
        elements = [Paragraph(f"Bill of Quantities — Job {boq.job_id}", styles["Title"]),
                    Spacer(1, 6 * mm)]
        data = [["Item", "Description", "Unit", "Qty", "Rate", "Amount", "Category"]]
        for r in boq.rows:
            data.append([r.item_code, r.description, r.unit, f"{r.quantity:g}",
                         f"{r.unit_rate:g}", f"{r.amount:,.2f}", r.category])
        data.append(["", "GRAND TOTAL", "", "", "", f"{boq.grand_total:,.2f}", ""])
        table = Table(data, repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#14273E")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("GRID", (0, 0), (-1, -2), 0.4, colors.grey),
            ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
            ("ALIGN", (3, 1), (5, -1), "RIGHT"),
        ]))
        elements.append(table)
        doc.build(elements)
        logger.info("BOQ PDF written -> %s", destination)
        return destination

    # ---------------------------------------------------------------- #
    # IPC PDF
    # ---------------------------------------------------------------- #
    def ipc_pdf(self, cert: PaymentCertificate, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        doc = SimpleDocTemplate(str(destination), pagesize=landscape(A4),
                                topMargin=15 * mm, bottomMargin=15 * mm)
        styles = getSampleStyleSheet()
        elements = [
            Paragraph(f"Interim Payment Certificate No. {cert.certificate_number}", styles["Title"]),
            Paragraph(f"Job {cert.job_id} · {cert.contractor or 'Contractor'} · "
                      f"{cert.period_start} to {cert.period_end}", styles["Normal"]),
            Spacer(1, 6 * mm),
        ]
        data = [["Item", "Description", "Unit", "BOQ Qty", "This Exec.",
                 "Cum. Exec.", "Rate", "This Amount", "Cum. Amount"]]
        for l in cert.lines:
            data.append([l.boq_item_code, l.description, l.unit, f"{l.boq_quantity:g}",
                         f"{l.this_executed:g}", f"{l.cumulative_executed:g}",
                         f"{l.unit_rate:g}", f"{l.this_amount:,.2f}", f"{l.cumulative_amount:,.2f}"])
        table = Table(data, repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#14273E")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTSIZE", (0, 0), (-1, -1), 7),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
            ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
        ]))
        elements.append(table)
        elements.append(Spacer(1, 6 * mm))

        summary = [
            ["Gross work done", f"{cert.gross_work_done:,.2f}"],
            ["Variations", f"{cert.variation_total:,.2f}"],
            ["Total work this period", f"{cert.total_work_this_period:,.2f}"],
            [f"Retention ({cert.retention_percent}%)", f"-{cert.retention_amount:,.2f}"],
            [f"Advance recovery ({cert.advance_recovery_percent}%)", f"-{cert.advance_recovery_amount:,.2f}"],
            [f"NET PAYABLE ({cert.currency})", f"{cert.net_payable:,.2f}"],
        ]
        stable = Table(summary, colWidths=[80 * mm, 50 * mm])
        stable.setStyle(TableStyle([
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
            ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e9edf2")),
            ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ]))
        elements.append(stable)
        doc.build(elements)
        logger.info("IPC PDF written -> %s", destination)
        return destination
