"""Minimal glTF 2.0 exporter for a :class:`ThreeDScene`.

Emits a self-contained ``.gltf`` (JSON + base64 embedded buffer) with box and
cylinder meshes. No third-party dependency — the geometry buffers are built
by hand and base64-embedded via a data URI so the file loads in any glTF
viewer (Three.js, Babylon.js, Windows 3D Viewer, Blender).
"""

from __future__ import annotations

import base64
import json
import struct

from app.schemas.drawings import ThreeDScene

_SCALE = 0.001  # mm -> metres


def _hex_to_rgb(color: str) -> list[float]:
    color = color.lstrip("#")
    if len(color) != 6:
        return [0.6, 0.65, 0.7, 1.0]
    r = int(color[0:2], 16) / 255.0
    g = int(color[2:4], 16) / 255.0
    b = int(color[4:6], 16) / 255.0
    return [r, g, b, 1.0]


def _box_mesh(cx, cy, cz, dx, dy, dz):
    hx, hy, hz = dx / 2, dy / 2, dz / 2
    v = [
        (cx - hx, cy - hy, cz - hz), (cx + hx, cy - hy, cz - hz),
        (cx + hx, cy + hy, cz - hz), (cx - hx, cy + hy, cz - hz),
        (cx - hx, cy - hy, cz + hz), (cx + hx, cy - hy, cz + hz),
        (cx + hx, cy + hy, cz + hz), (cx - hx, cy + hy, cz + hz),
    ]
    idx = [
        0, 1, 2, 0, 2, 3, 4, 6, 5, 4, 7, 6,
        0, 4, 5, 0, 5, 1, 1, 5, 6, 1, 6, 2,
        2, 6, 7, 2, 7, 3, 3, 7, 4, 3, 4, 0,
    ]
    return v, idx


def _cylinder_mesh(x1, y1, z1, x2, y2, z2, radius, segments=6):
    import math as _m
    ax, ay, az = x2 - x1, y2 - y1, z2 - z1
    length = _m.sqrt(ax * ax + ay * ay + az * az) or 1.0
    ux, uy, uz = ax / length, ay / length, az / length
    # arbitrary perpendicular
    if abs(ux) < 0.9:
        px, py, pz = 0.0, -uz, uy
    else:
        px, py, pz = -uz, 0.0, ux
    pl = _m.sqrt(px * px + py * py + pz * pz) or 1.0
    px, py, pz = px / pl, py / pl, pz / pl
    qx = uy * pz - uz * py
    qy = uz * px - ux * pz
    qz = ux * py - uy * px
    verts = []
    for end, (ex, ey, ez) in enumerate([(x1, y1, z1), (x2, y2, z2)]):
        for s in range(segments):
            ang = 2 * _m.pi * s / segments
            cosr, sinr = _m.cos(ang) * radius, _m.sin(ang) * radius
            verts.append((ex + px * cosr + qx * sinr,
                          ey + py * cosr + qy * sinr,
                          ez + pz * cosr + qz * sinr))
    idx = []
    for s in range(segments):
        n = (s + 1) % segments
        a, b = s, n
        c, d = s + segments, n + segments
        idx += [a, b, c, b, d, c]
    return verts, idx


class GLTFExporter:
    """Build a glTF 2.0 JSON document for a scene."""

    def to_gltf(self, scene: ThreeDScene) -> dict:
        blob = bytearray()
        accessors = []
        buffer_views = []
        meshes = []
        nodes = []
        materials = []
        mat_cache: dict[str, int] = {}

        def material_for(color: str) -> int:
            if color not in mat_cache:
                mat_cache[color] = len(materials)
                materials.append({
                    "pbrMetallicRoughness": {
                        "baseColorFactor": _hex_to_rgb(color),
                        "metallicFactor": 0.1,
                        "roughnessFactor": 0.8,
                    }
                })
            return mat_cache[color]

        def add_mesh(verts, idx, color):
            nonlocal blob
            # positions
            pos_offset = len(blob)
            xs = [v[0] * _SCALE for v in verts]
            ys = [v[1] * _SCALE for v in verts]
            zs = [v[2] * _SCALE for v in verts]
            for v in verts:
                blob += struct.pack("<fff", v[0] * _SCALE, v[1] * _SCALE, v[2] * _SCALE)
            pos_len = len(blob) - pos_offset
            while len(blob) % 4:
                blob += b"\x00"
            idx_offset = len(blob)
            for i in idx:
                blob += struct.pack("<H", i)
            idx_len = len(blob) - idx_offset
            while len(blob) % 4:
                blob += b"\x00"

            pos_view = len(buffer_views)
            buffer_views.append({"buffer": 0, "byteOffset": pos_offset,
                                 "byteLength": pos_len, "target": 34962})
            idx_view = len(buffer_views)
            buffer_views.append({"buffer": 0, "byteOffset": idx_offset,
                                 "byteLength": idx_len, "target": 34963})

            pos_acc = len(accessors)
            accessors.append({
                "bufferView": pos_view, "componentType": 5126, "count": len(verts),
                "type": "VEC3",
                "min": [min(xs), min(ys), min(zs)],
                "max": [max(xs), max(ys), max(zs)],
            })
            idx_acc = len(accessors)
            accessors.append({
                "bufferView": idx_view, "componentType": 5123,
                "count": len(idx), "type": "SCALAR",
            })

            mesh_idx = len(meshes)
            meshes.append({"primitives": [{
                "attributes": {"POSITION": pos_acc},
                "indices": idx_acc,
                "material": material_for(color),
            }]})
            nodes.append({"mesh": mesh_idx})

        for b in scene.boxes:
            v, i = _box_mesh(b.cx, b.cy, b.cz, b.dx, b.dy, b.dz)
            add_mesh(v, i, b.color)
        for c in scene.cylinders:
            v, i = _cylinder_mesh(c.x1, c.y1, c.z1, c.x2, c.y2, c.z2, c.radius_mm)
            add_mesh(v, i, c.color)

        uri = "data:application/octet-stream;base64," + base64.b64encode(bytes(blob)).decode("ascii")
        return {
            "asset": {"version": "2.0", "generator": "ConstructionAI"},
            "scene": 0,
            "scenes": [{"nodes": list(range(len(nodes)))}],
            "nodes": nodes,
            "meshes": meshes,
            "materials": materials or [{"pbrMetallicRoughness": {"baseColorFactor": [0.6, 0.6, 0.6, 1]}}],
            "accessors": accessors,
            "bufferViews": buffer_views,
            "buffers": [{"byteLength": len(blob), "uri": uri}],
        }

    def to_json(self, scene: ThreeDScene) -> str:
        return json.dumps(self.to_gltf(scene))
