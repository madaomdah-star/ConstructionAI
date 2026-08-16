"""Builds a 3D scene (primitives) from analysis results.

The builder is deliberately format-agnostic: it emits axis-aligned boxes and
cylinders that the SVG and glTF exporters consume. Two subjects are supported:

- ``rebar``    — each BBS bar group drawn as a cylinder with real diameter.
- ``formwork`` — member outline boxes + plywood/waler/prop boxes.
- ``combined`` — both, offset so they don't overlap visually.
"""

from __future__ import annotations

from app.core.logging import get_logger
from app.schemas.bbs import BarBendingSchedule
from app.schemas.drawings import (
    ThreeDLabel,
    ThreeDPrimitiveBox,
    ThreeDPrimitiveCylinder,
    ThreeDScene,
    ThreeDSceneBox,
)
from app.schemas.enums import MemberType
from app.schemas.reinforcement import DetectedMember

logger = get_logger(__name__)

_MEMBER_COLORS = {
    MemberType.BEAM: "#7c8ea0",
    MemberType.COLUMN: "#6b7a8c",
    MemberType.SLAB: "#9aa6b2",
    MemberType.WALL: "#8a97a6",
    MemberType.FOOTING: "#5f6d7c",
    MemberType.UNKNOWN: "#aab2bb",
}


class SceneBuilder:
    """Constructs :class:`ThreeDScene` objects from members and a BBS."""

    def build(
        self,
        job_id: str,
        subject: str,
        members: list[DetectedMember],
        bbs: BarBendingSchedule | None = None,
    ) -> ThreeDScene:
        boxes: list[ThreeDPrimitiveBox] = []
        cylinders: list[ThreeDPrimitiveCylinder] = []
        labels: list[ThreeDLabel] = []

        cursor_x = 0.0
        gap = 1500.0
        for m in members:
            L = m.span_length_mm or 1000.0
            w = m.width_mm or 300.0
            d = m.depth_mm or 300.0
            cx = cursor_x + L / 2.0
            cy = w / 2.0
            cz = d / 2.0

            if subject in ("formwork", "combined"):
                boxes.append(ThreeDPrimitiveBox(
                    label=m.label or m.member_id, role="member_outline",
                    cx=cx, cy=cy, cz=cz, dx=L, dy=w, dz=d,
                    color=_MEMBER_COLORS.get(m.member_type, "#aab2bb"),
                ))
                labels.append(ThreeDLabel(text=m.label or m.member_id, x=cx, y=cy, z=cz + d / 2 + 100))

            if subject in ("rebar", "combined") and bbs:
                cylinders += self._rebar_for_member(m, bbs, cx, cy, cz, L, w, d)

            cursor_x += L + gap

        bounds = self._bounds(boxes, cylinders)
        scene = ThreeDScene(
            job_id=job_id, subject=subject,
            boxes=boxes, cylinders=cylinders, labels=labels, bounds=bounds,
        )
        logger.info("Built %s 3D scene for job %s: %d boxes, %d cylinders",
                    subject, job_id, len(boxes), len(cylinders))
        return scene

    def _rebar_for_member(self, m: DetectedMember, bbs: BarBendingSchedule,
                          cx: float, cy: float, cz: float,
                          L: float, w: float, d: float) -> list[ThreeDPrimitiveCylinder]:
        cyls: list[ThreeDPrimitiveCylinder] = []
        items = [it for it in bbs.items
                 if it.member == (m.label or "") or it.member == m.member_id]
        if not items:
            return cyls
        cover = 40.0
        x0 = cx - L / 2 + cover
        x1 = cx + L / 2 - cover
        for i, it in enumerate(items[:12]):
            # spread bars across the section width at the bottom fibre
            n = max(1, min(it.quantity, 8))
            for b in range(n):
                y = cy - w / 2 + cover + (w - 2 * cover) * (b / max(1, n - 1) if n > 1 else 0.5)
                z = cz - d / 2 + cover + i * (it.diameter_mm + 5)
                cyls.append(ThreeDPrimitiveCylinder(
                    label=it.bar_mark, role="rebar",
                    x1=x0, y1=y, z1=z, x2=x1, y2=y, z2=z,
                    radius_mm=it.diameter_mm / 2.0,
                    color="#d8231d",
                ))
        return cyls

    @staticmethod
    def _bounds(boxes: list[ThreeDPrimitiveBox],
                cylinders: list[ThreeDPrimitiveCylinder]) -> ThreeDSceneBox:
        xs: list[float] = []
        ys: list[float] = []
        zs: list[float] = []
        for b in boxes:
            xs += [b.cx - b.dx / 2, b.cx + b.dx / 2]
            ys += [b.cy - b.dy / 2, b.cy + b.dy / 2]
            zs += [b.cz - b.dz / 2, b.cz + b.dz / 2]
        for c in cylinders:
            xs += [c.x1, c.x2]
            ys += [c.y1, c.y2]
            zs += [c.z1, c.z2]
        if not xs:
            return ThreeDSceneBox()
        return ThreeDSceneBox(
            x_min=min(xs), y_min=min(ys), z_min=min(zs),
            x_max=max(xs), y_max=max(ys), z_max=max(zs),
        )
