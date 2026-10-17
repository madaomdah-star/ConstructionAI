"""Block / XREF insertion transforms (4x4 homogeneous, column vectors).

    WCS_point = M @ [x, y, z, 1]   with
    M = OCS(normal) . T(insert) . Rz(rotation) . S(sx, sy, sz) . T(-base_point)

* ``insert`` is in the INSERT's OCS (DXF group 10), so the OCS->WCS
  rotation (AutoCAD arbitrary-axis algorithm) is applied last.
* ``base_point`` is the block definition base (for an XREF: the child
  drawing's INSBASE as captured by the host).
* nested transforms compose as  M_world = M_parent @ M_child.

Unit conversion between host and XREF is *baked into the stored insert
scale* by AutoCAD (verified: DOORS(mm) at user scale 2 in an inch host is
stored as sx = 2/25.4).  It is therefore never applied twice here; it is
only reported (see :func:`unit_factor`).
"""
from __future__ import annotations

import math

import numpy as np

ARBITRARY_AXIS_LIMIT = 1.0 / 64.0

# INSUNITS -> metres (DXF reference)
INSUNITS_TO_M = {
    1: 0.0254, 2: 0.3048, 3: 1609.344, 4: 0.001, 5: 0.01, 6: 1.0, 7: 1000.0,
    8: 2.54e-8, 9: 2.54e-5, 10: 0.9144, 11: 1e-10, 12: 1e-9, 13: 1e-6,
    14: 0.1, 15: 10.0, 16: 100.0, 17: 1e9, 18: 1.495978707e11,
    19: 9.4607304725808e15, 20: 3.0856775814913673e16,
    21: 0.3048006096012192, 22: 0.0254000508001016, 23: 0.9144018288036576,
    24: 1609.3472186944373,
}
INSUNITS_NAME = {0: "unitless", 1: "inch", 2: "feet", 3: "mile", 4: "mm", 5: "cm",
                 6: "m", 7: "km", 8: "microinch", 9: "mil", 10: "yard", 11: "angstrom",
                 12: "nanometer", 13: "micron", 14: "decimeter", 15: "decameter",
                 16: "hectometer", 17: "gigameter", 18: "AU", 19: "light year",
                 20: "parsec", 21: "US survey feet", 22: "US survey inch",
                 23: "US survey yard", 24: "US survey mile"}


def unit_factor(child_insunits: int, host_insunits: int) -> float | None:
    """Scale that converts child drawing units into host units, or None if
    either side is unitless/unknown (AutoCAD then applies no conversion)."""
    a = INSUNITS_TO_M.get(child_insunits)
    b = INSUNITS_TO_M.get(host_insunits)
    if a is None or b is None:
        return None
    return a / b


def ocs_axes(normal) -> np.ndarray:
    """3x3 matrix whose columns are the OCS X, Y, Z axes in WCS."""
    n = np.asarray(normal, dtype=float)
    norm = np.linalg.norm(n)
    if not math.isfinite(norm) or norm == 0:
        raise ValueError(f"invalid extrusion vector {normal!r}")
    az = n / norm
    if abs(az[0]) < ARBITRARY_AXIS_LIMIT and abs(az[1]) < ARBITRARY_AXIS_LIMIT:
        ax = np.cross([0.0, 1.0, 0.0], az)
    else:
        ax = np.cross([0.0, 0.0, 1.0], az)
    ax /= np.linalg.norm(ax)
    ay = np.cross(az, ax)
    ay /= np.linalg.norm(ay)
    return np.column_stack([ax, ay, az])


def translation(v) -> np.ndarray:
    m = np.eye(4)
    m[:3, 3] = np.asarray(v, dtype=float)[:3]
    return m


def rotation_z(angle_rad: float) -> np.ndarray:
    c, s = math.cos(angle_rad), math.sin(angle_rad)
    m = np.eye(4)
    m[0, 0], m[0, 1], m[1, 0], m[1, 1] = c, -s, s, c
    return m


def scaling(sx: float, sy: float, sz: float) -> np.ndarray:
    return np.diag([sx, sy, sz, 1.0])


def insert_matrix(insert, sx: float = 1.0, sy: float = 1.0, sz: float = 1.0,
                  rotation_rad: float = 0.0, normal=(0.0, 0.0, 1.0),
                  base_point=(0.0, 0.0, 0.0)) -> np.ndarray:
    ocs = np.eye(4)
    ocs[:3, :3] = ocs_axes(normal)
    return (ocs @ translation(insert) @ rotation_z(rotation_rad)
            @ scaling(sx, sy, sz) @ translation(-np.asarray(base_point, dtype=float)))


def apply(m: np.ndarray, point) -> np.ndarray:
    p = np.ones(4)
    p[:3] = np.asarray(point, dtype=float)[:3]
    return (m @ p)[:3]


def compose(*matrices: np.ndarray) -> np.ndarray:
    out = np.eye(4)
    for m in matrices:
        out = out @ m
    return out


def decompose_2d(m: np.ndarray) -> dict:
    """Report translation / rotation / scale of a Z-axis-aligned transform."""
    sx = float(np.linalg.norm(m[:3, 0]))
    sy = float(np.linalg.norm(m[:3, 1]))
    sz = float(np.linalg.norm(m[:3, 2]))
    det = float(np.linalg.det(m[:3, :3]))
    rot = math.degrees(math.atan2(m[1, 0], m[0, 0]))
    return {"translation": [float(v) for v in m[:3, 3]], "rotation_deg": rot,
            "scale": [sx, sy, sz], "mirrored": det < 0}


def is_finite_matrix(m: np.ndarray) -> bool:
    return bool(np.all(np.isfinite(m)))


def to_list(m: np.ndarray) -> list[list[float]]:
    return [[float(v) for v in row] for row in m]
