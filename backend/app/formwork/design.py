"""Shared formwork design primitives & design checks."""

from __future__ import annotations

from app.schemas.formwork import DesignCheck


def check(label: str, description: str, demand: float | None, capacity: float | None,
          unit: str | None = None) -> DesignCheck:
    """Build a DesignCheck with pass/fail computed from demand vs capacity."""
    if demand is None or capacity is None:
        return DesignCheck(
            code=label,
            description=description,
            passed=False,
            demand=demand,
            capacity=capacity,
            unit=unit,
            message="missing data",
        )
    passed = demand <= capacity
    message = None if passed else f"demand/capacity = {demand / capacity:.2f}"
    return DesignCheck(
        code=label,
        description=description,
        passed=passed,
        demand=demand,
        capacity=capacity,
        unit=unit,
        message=message,
    )


def concrete_pressure_kpa(slam_height_mm: float, rate_m_per_h: float = 2.0,
                          density_kn_m3: float = 24.0) -> float:
    """Simplified CIRIA 108 / ACI 347 lateral pressure envelope (kPa).

    For walls and columns this side-loads the formwork and governs tie/spacing.
    Returns the design pressure along the height (conservative hydrostatic cap
    when pour rate is fast relative to hardening).
    """
    hydrostatic = density_kn_m3 * (slam_height_mm / 1000.0)
    aci_envelope = 7.2 + 784 * rate_m_per_h / (17.8 + 18.4)  # simplified ACI 347 Eq (2-2)
    return round(min(hydrostatic, aci_envelope), 2)
