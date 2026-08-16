"""BBS reference helpers for the BBS module.

These short utilities centralise the diameter/weight facts used both by the
BBSEngine (Part 1) and by external BBS consumers (BOQ engine, reporters).
"""

from __future__ import annotations

from app.schemas.bbs import BarBendingSchedule


def total_steel_kg(bbs: BarBendingSchedule) -> float:
    """Sum of all BBS item weights (kg)."""
    return bbs.total_weight_kg


def total_steel_tons(bbs: BarBendingSchedule) -> float:
    return round(total_steel_kg(bbs) / 1000.0, 3)
