"""Isometric SVG/HTML exporter for a :class:`ThreeDScene`.

Projects the 3D primitives with a simple isometric transform and renders an
SVG wireframe wrapped in a self-contained HTML page. No external viewer or
dependency required — ideal for quick QA review.
"""

from __future__ import annotations

import html
import math

from app.schemas.drawings import ThreeDScene

_ISO_ANGLE = math.radians(30.0)
_COS = math.cos(_ISO_ANGLE)
_SIN = math.sin(_ISO_ANGLE)


def _project(x: float, y: float, z: float) -> tuple[float, float]:
    """Isometric projection of a 3D point to 2D screen space."""
    sx = (x - y) * _COS
    sy = (x + y) * _SIN - z
    return sx, sy


def _box_edges(b) -> list[tuple[float, float, float]]:
    hx, hy, hz = b.dx / 2, b.dy / 2, b.dz / 2
    return [
        (b.cx + sx * hx, b.cy + sy * hy, b.cz + sz * hz)
        for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)
    ]


_BOX_EDGE_PAIRS = [
    (0, 1), (0, 2), (0, 4), (3, 1), (3, 2), (3, 7),
    (5, 1), (5, 4), (5, 7), (6, 2), (6, 4), (6, 7),
]


class SVGExporter:
    """Render a scene to an isometric SVG string and HTML page."""

    def to_svg(self, scene: ThreeDScene, width: int = 1100, height: int = 800) -> str:
        pts2d: list[tuple[float, float]] = []
        elements: list[str] = []

        for b in scene.boxes:
            verts = _box_edges(b)
            proj = [_project(*v) for v in verts]
            pts2d += proj
            for a, c in _BOX_EDGE_PAIRS:
                x1, y1 = proj[a]
                x2, y2 = proj[c]
                elements.append(
                    f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
                    f'stroke="{html.escape(b.color)}" stroke-width="1.2" />'
                )

        for c in scene.cylinders:
            x1, y1 = _project(c.x1, c.y1, c.z1)
            x2, y2 = _project(c.x2, c.y2, c.z2)
            pts2d += [(x1, y1), (x2, y2)]
            sw = max(1.0, c.radius_mm / 4.0)
            elements.append(
                f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
                f'stroke="{html.escape(c.color)}" stroke-width="{sw:.1f}" '
                f'stroke-linecap="round" />'
            )

        if not pts2d:
            return f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}"></svg>'

        xs = [p[0] for p in pts2d]
        ys = [p[1] for p in pts2d]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        span_x = max(max_x - min_x, 1.0)
        span_y = max(max_y - min_y, 1.0)
        pad = 40
        scale = min((width - 2 * pad) / span_x, (height - 2 * pad) / span_y)

        transformed = (
            f'<g transform="translate({pad},{pad}) scale({scale:.4f}) '
            f'translate({-min_x:.1f},{-min_y:.1f})">'
            + "".join(elements) + "</g>"
        )
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" style="background:#0f1620">{transformed}</svg>'
        )

    def to_html(self, scene: ThreeDScene) -> str:
        svg = self.to_svg(scene)
        subject = html.escape(scene.subject)
        return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>3D {subject} — {html.escape(scene.job_id)}</title>
<style>
 body{{margin:0;background:#0f1620;color:#dfe6ee;font-family:system-ui,sans-serif}}
 header{{padding:12px 20px;background:#14273e}}
 header h1{{margin:0;font-size:16px}}
 .meta{{font-size:12px;opacity:.75}}
 main{{padding:16px;display:flex;justify-content:center}}
</style></head>
<body>
<header><h1>ConstructionAI — 3D {subject}</h1>
<div class="meta">job {html.escape(scene.job_id)} · {len(scene.boxes)} boxes · {len(scene.cylinders)} bars · isometric wireframe</div></header>
<main>{svg}</main>
</body></html>"""
