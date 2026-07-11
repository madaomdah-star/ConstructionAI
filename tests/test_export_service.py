"""Tests for BBS export writers."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from openpyxl import load_workbook

from app.schemas.bbs import BarBendingSchedule, BBSItem
from app.schemas.enums import ExportFormat
from app.services.export_service import ExportService


def _schedule() -> BarBendingSchedule:
    item = BBSItem(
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
    return BarBendingSchedule(job_id="job1", items=[item])


def test_json_export_round_trips(tmp_path: Path) -> None:
    dest = tmp_path / "bbs.json"
    ExportService().export(_schedule(), ExportFormat.JSON, dest)

    data = json.loads(dest.read_text(encoding="utf-8"))
    assert data["job_id"] == "job1"
    assert len(data["items"]) == 1
    assert data["items"][0]["bar_mark"] == "BM-001"


def test_csv_export_has_header_and_row(tmp_path: Path) -> None:
    dest = tmp_path / "bbs.csv"
    ExportService().export(_schedule(), ExportFormat.CSV, dest)

    with dest.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))

    assert rows[0][0] == "Bar Mark"
    assert rows[1][0] == "BM-001"
    assert any(row and row[0] == "" and "TOTAL" in row for row in rows)


def test_excel_export_readable(tmp_path: Path) -> None:
    dest = tmp_path / "bbs.xlsx"
    ExportService().export(_schedule(), ExportFormat.EXCEL, dest)

    workbook = load_workbook(dest)
    sheet = workbook.active
    assert sheet["A1"].value == "Bar Mark"
    assert sheet["A2"].value == "BM-001"


def test_pdf_export_produces_valid_pdf(tmp_path: Path) -> None:
    dest = tmp_path / "bbs.pdf"
    ExportService().export(_schedule(), ExportFormat.PDF, dest)

    assert dest.exists()
    assert dest.read_bytes()[:4] == b"%PDF"
