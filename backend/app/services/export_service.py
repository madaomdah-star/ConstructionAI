"""BBS export — JSON, CSV, Excel, and PDF writers.

Each writer takes a fully-built :class:`BarBendingSchedule` and a destination
path and returns the path it wrote. Column order and headers are shared
across formats via :data:`_COLUMNS` so every export stays consistent.
"""

from __future__ import annotations

import csv
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, A4
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet

from app.core.exceptions import ValidationError
from app.core.logging import get_logger
from app.schemas.bbs import BarBendingSchedule, BBSItem
from app.schemas.enums import ExportFormat

logger = get_logger(__name__)

_COLUMNS: list[tuple[str, str]] = [
    ("bar_mark", "Bar Mark"),
    ("member", "Member"),
    ("member_type", "Type"),
    ("diameter_mm", "Dia (mm)"),
    ("shape_code", "Shape Code"),
    ("steel_grade", "Grade"),
    ("cutting_length_mm", "Cutting Length (mm)"),
    ("quantity", "Qty"),
    ("total_length_m", "Total Length (m)"),
    ("unit_weight_kg_per_m", "Unit Wt (kg/m)"),
    ("total_weight_kg", "Total Wt (kg)"),
    ("remarks", "Remarks"),
]

_HEADER_FILL = PatternFill(start_color="1F2937", end_color="1F2937", fill_type="solid")


class ExportService:
    """Writes a Bar Bending Schedule to disk in the requested format."""

    def export(self, schedule: BarBendingSchedule, fmt: ExportFormat, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        writer = {
            ExportFormat.JSON: self._export_json,
            ExportFormat.CSV: self._export_csv,
            ExportFormat.EXCEL: self._export_excel,
            ExportFormat.PDF: self._export_pdf,
        }.get(fmt)
        if writer is None:
            raise ValidationError(f"Unsupported export format: {fmt}")
        writer(schedule, destination)
        logger.info("Exported BBS for job %s as %s -> %s", schedule.job_id, fmt.value, destination)
        return destination

    # ------------------------------------------------------------------ #
    @staticmethod
    def _export_json(schedule: BarBendingSchedule, destination: Path) -> None:
        destination.write_text(schedule.model_dump_json(indent=2), encoding="utf-8")

    @staticmethod
    def _export_csv(schedule: BarBendingSchedule, destination: Path) -> None:
        with destination.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(header for _, header in _COLUMNS)
            for item in schedule.items:
                writer.writerow(_row_values(item))
            writer.writerow([])
            writer.writerow(["", "", "", "", "", "", "", "TOTAL", schedule.total_length_m, "", schedule.total_weight_kg, ""])

    @staticmethod
    def _export_excel(schedule: BarBendingSchedule, destination: Path) -> None:
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "BBS"

        header_font = Font(bold=True, color="FFFFFF")
        header_fill_row = 1
        for col_idx, (_, header) in enumerate(_COLUMNS, start=1):
            cell = sheet.cell(row=header_fill_row, column=col_idx, value=header)
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center")
            cell.fill = _HEADER_FILL

        for row_idx, item in enumerate(schedule.items, start=2):
            for col_idx, value in enumerate(_row_values(item), start=1):
                sheet.cell(row=row_idx, column=col_idx, value=value)

        total_row = len(schedule.items) + 3
        sheet.cell(row=total_row, column=7, value="TOTAL").font = Font(bold=True)
        sheet.cell(row=total_row, column=9, value=schedule.total_length_m).font = Font(bold=True)
        sheet.cell(row=total_row, column=11, value=schedule.total_weight_kg).font = Font(bold=True)

        for col_idx, (_, header) in enumerate(_COLUMNS, start=1):
            sheet.column_dimensions[get_column_letter(col_idx)].width = max(12, len(header) + 2)

        workbook.save(destination)

    @staticmethod
    def _export_pdf(schedule: BarBendingSchedule, destination: Path) -> None:
        doc = SimpleDocTemplate(str(destination), pagesize=landscape(A4), topMargin=15 * mm, bottomMargin=15 * mm)
        styles = getSampleStyleSheet()
        elements = [
            Paragraph(f"Bar Bending Schedule — Job {schedule.job_id}", styles["Title"]),
            Spacer(1, 6 * mm),
        ]

        table_data = [[header for _, header in _COLUMNS]]
        for item in schedule.items:
            table_data.append([str(v) for v in _row_values(item)])
        table_data.append(
            ["", "", "", "", "", "", "TOTAL", "", str(schedule.total_length_m), "", str(schedule.total_weight_kg), ""]
        )

        table = Table(table_data, repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F2937")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTSIZE", (0, 0), (-1, -1), 7),
                    ("GRID", (0, 0), (-1, -2), 0.4, colors.grey),
                    ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                    ("ALIGN", (3, 1), (-1, -1), "CENTER"),
                ]
            )
        )
        elements.append(table)
        doc.build(elements)


def _row_values(item: BBSItem) -> list:
    return [getattr(item, field) if getattr(item, field) is not None else "" for field, _ in _COLUMNS]
