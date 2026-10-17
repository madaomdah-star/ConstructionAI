"""PHASE 9 - Entity, geometry and text extraction from the validated DXF.

Every record separates
  cad_fact          values stored in the CAD database (never altered)
  derived_geometry  values computed by this software (method recorded)
and carries a ``source`` block for traceability (drawing, handle, layer,
layout, block).  Nothing is repaired; problems are flagged per entity.
"""
from __future__ import annotations

import hashlib
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import ezdxf
from ezdxf import bbox as ezbbox
from ezdxf.document import Drawing
from ezdxf.entities import DXFGraphic
from ezdxf.math import Vec3

from .dxf_reader import dget
from .text_quality import assess, clean_text

EXTREME_COORD = 1.0e8
ZERO_TOL = 1.0e-9
FLATTEN_DIST = 0.01            # max sagitta for curve flattening (drawing units)

SUPPORTED = {
    "LINE", "LWPOLYLINE", "POLYLINE", "CIRCLE", "ARC", "ELLIPSE", "SPLINE", "HATCH",
    "SOLID", "TRACE", "3DFACE", "TEXT", "MTEXT", "DIMENSION", "ARC_DIMENSION",
    "LARGE_RADIAL_DIMENSION", "LEADER", "MULTILEADER", "INSERT", "ATTRIB", "ATTDEF",
    "POINT", "XLINE", "RAY", "WIPEOUT", "VIEWPORT", "IMAGE", "MLINE", "ACAD_TABLE",
    "HELIX", "TOLERANCE", "SHAPE", "MESH", "OLE2FRAME",
}
# geometry stored as ACIS/SAT: facts kept, geometry not derivable without a kernel
PARTIAL = {"REGION", "3DSOLID", "BODY", "SURFACE", "EXTRUDEDSURFACE", "LOFTEDSURFACE",
           "REVOLVEDSURFACE", "SWEPTSURFACE", "PLANESURFACE", "NURBSURFACE"}
PROXY = {"ACAD_PROXY_ENTITY"}


def _v(p) -> list[float]:
    p = Vec3(p)
    return [p.x, p.y, p.z]


def _finite(vals) -> bool:
    return all(math.isfinite(x) for x in vals)


@dataclass
class ExtractionResult:
    records: list[dict]
    block_records: list[dict]
    texts: list[dict]
    unsupported: list[dict]
    stats: dict
    sanity: dict[str, list[dict]] = field(default_factory=dict)


def _bbox(e: DXFGraphic, cache) -> list[float] | None:
    try:
        bb = ezbbox.extents([e], cache=cache)
    except Exception:
        return None
    if not bb.has_data:
        return None
    vals = [bb.extmin.x, bb.extmin.y, bb.extmin.z, bb.extmax.x, bb.extmax.y, bb.extmax.z]
    return vals if _finite(vals) else None


def _path_length(e) -> float | None:
    try:
        from ezdxf import path as ezpath
        p = ezpath.make_path(e)
        pts = list(p.flattening(FLATTEN_DIST))
    except Exception:
        return None
    return sum(a.distance(b) for a, b in zip(pts, pts[1:]))


def bulge_metrics(pts: list[tuple[float, float, float]], closed: bool) -> tuple[float, float | None]:
    """Exact length and (if closed) area of a polyline with bulge arcs.

    pts: (x, y, bulge).  Segment arc: theta = 4*atan(b), arc = c*theta/(2 sin(theta/2));
    area = shoelace + sum(sign(b) * r^2/2 * (theta - sin theta)).  Positive bulge is a
    counter-clockwise arc, i.e. it bulges to the right of the travel direction."""
    n = len(pts)
    segs = n if closed else n - 1
    length = 0.0
    shoelace = 0.0
    arcs = 0.0
    for i in range(max(segs, 0)):
        x0, y0, b = pts[i]
        x1, y1, _ = pts[(i + 1) % n]
        c = math.hypot(x1 - x0, y1 - y0)
        shoelace += x0 * y1 - x1 * y0
        if b and c > 0:
            th = 4.0 * math.atan(abs(b))
            r = c / (2.0 * math.sin(th / 2.0))
            length += r * th
            arcs += (1 if b > 0 else -1) * 0.5 * r * r * (th - math.sin(th))
        else:
            length += c
    if not closed:
        return length, None
    signed = 0.5 * shoelace
    # positive bulge adds area to a CCW outline (and removes it from a CW one)
    return length, abs(signed + arcs if signed >= 0 else signed + arcs)


def _polyline_points(e, flatten=True) -> list[tuple[float, float]]:
    from ezdxf import path as ezpath
    p = ezpath.make_path(e)
    return [(v.x, v.y) for v in p.flattening(FLATTEN_DIST)]


def _polygon_checks(e, closed: bool, d: dict, flags: list[str]) -> None:
    try:
        from shapely.geometry import LineString, Polygon
        pts = _polyline_points(e)
    except Exception:
        return
    if len(pts) < 2:
        flags.append("DEGENERATE_POLYLINE")
        return
    if closed:
        if len(pts) >= 3:
            poly = Polygon(pts)
            d["area"] = abs(poly.area)
            d["area_method"] = f"shapely polygon of flattened outline (sagitta {FLATTEN_DIST})"
            if d["area"] < ZERO_TOL:
                flags.append("ZERO_AREA_CLOSED")
            if not poly.is_valid:
                flags.append("SELF_INTERSECTION")
    else:
        ls = LineString(pts)
        if not ls.is_simple:
            flags.append("SELF_INTERSECTION")
        if Vec3(pts[0]).isclose(Vec3(pts[-1]), abs_tol=1e-6) and len(pts) > 2:
            flags.append("OPEN_BUT_ENDPOINTS_COINCIDE")


def _geometry(e, d: dict, flags: list[str]) -> dict:
    """Type-specific CAD facts; fills derived values into ``d``."""
    t = e.dxftype()
    g: dict = {}
    if t == "LINE":
        s, en = Vec3(e.dxf.start), Vec3(e.dxf.end)
        g = {"start": _v(s), "end": _v(en)}
        d["length"] = s.distance(en)
        if d["length"] < ZERO_TOL:
            flags.append("ZERO_LENGTH")
    elif t == "LWPOLYLINE":
        pts = [list(p) for p in e.get_points("xyseb")]
        g = {"vertices_xy_sw_ew_bulge": pts, "closed": e.closed,
             "elevation": e.dxf.get("elevation", 0.0), "const_width": e.dxf.get("const_width", 0.0)}
        d["closed"] = e.closed
        _polygon_checks(e, e.closed, d, flags)        # validity via shapely (flattened)
        ln, ar = bulge_metrics([(p[0], p[1], p[4]) for p in pts], e.closed)
        d["length"] = ln
        d["length_method"] = "exact (straight segments + closed-form bulge arcs)"
        if e.closed:
            d["area"] = ar
            d["area_method"] = "exact (shoelace + signed circular segments)"
        if d["length"] is not None and d["length"] < ZERO_TOL:
            flags.append("ZERO_LENGTH")
    elif t == "POLYLINE":
        g = {"mode": e.get_mode(), "closed": e.is_closed,
             "vertices": [_v(v.dxf.location) + [v.dxf.get("bulge", 0.0)] for v in e.vertices]}
        d["closed"] = e.is_closed
        if e.is_2d_polyline:
            _polygon_checks(e, e.is_closed, d, flags)
            ln, ar = bulge_metrics([(v.dxf.location.x, v.dxf.location.y, v.dxf.get("bulge", 0.0))
                                    for v in e.vertices], e.is_closed)
            d["length"] = ln
            d["length_method"] = "exact (straight segments + closed-form bulge arcs)"
            if e.is_closed:
                d["area"] = ar
                d["area_method"] = "exact (shoelace + signed circular segments)"
        elif e.is_3d_polyline:
            pts3 = [Vec3(v.dxf.location) for v in e.vertices]
            if e.is_closed and pts3:
                pts3.append(pts3[0])
            d["length"] = sum(a.distance(b) for a, b in zip(pts3, pts3[1:]))
            d["length_method"] = "exact (3D straight segments)"
    elif t == "CIRCLE":
        r = e.dxf.radius
        g = {"center": _v(e.dxf.center), "radius": r}
        d.update(radius=r, diameter=2 * r, length=2 * math.pi * r, area=math.pi * r * r,
                 closed=True)
        if r < ZERO_TOL:
            flags.append("ZERO_RADIUS")
    elif t == "ARC":
        r = e.dxf.radius
        sweep = (e.dxf.end_angle - e.dxf.start_angle) % 360.0 or 360.0
        g = {"center": _v(e.dxf.center), "radius": r, "start_angle": e.dxf.start_angle,
             "end_angle": e.dxf.end_angle}
        d.update(radius=r, diameter=2 * r, sweep_deg=sweep, length=r * math.radians(sweep))
        if r < ZERO_TOL:
            flags.append("ZERO_RADIUS")
    elif t == "ELLIPSE":
        g = {"center": _v(e.dxf.center), "major_axis": _v(e.dxf.major_axis),
             "ratio": e.dxf.ratio, "start_param": e.dxf.start_param, "end_param": e.dxf.end_param}
        d["length"] = _path_length(e)
        d["length_method"] = "flattened path"
    elif t == "SPLINE":
        g = {"degree": e.dxf.degree, "closed": e.closed,
             "control_points": [_v(p) for p in e.control_points],
             "fit_points": [_v(p) for p in e.fit_points], "knots": list(e.knots),
             "weights": list(e.weights)}
        d["length"] = _path_length(e)
        d["length_method"] = "flattened path"
    elif t == "HATCH":
        g = {"pattern": e.dxf.pattern_name, "solid": bool(e.dxf.solid_fill),
             "boundary_paths": len(e.paths), "associative": bool(e.dxf.associative),
             "elevation": _v(e.dxf.elevation)}
        try:
            from shapely.geometry import Polygon
            from shapely.ops import unary_union
            from ezdxf import path as ezpath
            polys = []
            for p in ezpath.from_hatch(e):
                pts = [(v.x, v.y) for v in p.flattening(FLATTEN_DIST)]
                if len(pts) >= 3:
                    polys.append(Polygon(pts).buffer(0))
            if polys:
                # even-odd: outer boundaries minus nested islands
                area = 0.0
                ordered = sorted(polys, key=lambda q: -q.area)
                for i, q in enumerate(ordered):
                    depth = sum(1 for o in ordered[:i] if o.contains(q))
                    area += q.area if depth % 2 == 0 else -q.area
                d["area"] = abs(area)
                d["area_method"] = "even-odd union of flattened boundary paths"
                _ = unary_union
        except Exception as exc:
            d["area"] = None
            d["area_note"] = f"hatch area not derivable: {exc!r}"
    elif t in ("SOLID", "TRACE", "3DFACE"):
        g = {"vertices": [_v(v) for v in e.wcs_vertices()] if hasattr(e, "wcs_vertices")
             else [_v(e.dxf.get(f"vtx{i}", (0, 0, 0))) for i in range(4)]}
    elif t == "POINT":
        g = {"location": _v(e.dxf.location)}
    elif t in ("XLINE", "RAY"):
        g = {"start": _v(e.dxf.start), "direction": _v(e.dxf.unit_vector)}
        d["infinite"] = True
        flags.append("INFINITE_CONSTRUCTION_LINE")
    elif t in ("TEXT", "ATTDEF", "ATTRIB"):
        g = {"insert": _v(e.dxf.insert), "height": e.dxf.get("height"),
             "rotation": e.dxf.get("rotation", 0.0), "style": e.dxf.get("style", "Standard"),
             "width_factor": e.dxf.get("width", 1.0)}
        if t != "TEXT":
            g["tag"] = e.dxf.get("tag")
    elif t == "MTEXT":
        g = {"insert": _v(e.dxf.insert), "char_height": e.dxf.get("char_height"),
             "width": e.dxf.get("width"), "rotation": e.get_rotation(),
             "style": e.dxf.get("style", "Standard"), "attachment_point": e.dxf.get("attachment_point")}
    elif t in ("DIMENSION", "ARC_DIMENSION", "LARGE_RADIAL_DIMENSION"):
        g = {"dimtype": e.dimtype, "defpoint": _v(e.dxf.defpoint),
             "defpoint2": _v(e.dxf.get("defpoint2", (0, 0, 0))),
             "defpoint3": _v(e.dxf.get("defpoint3", (0, 0, 0))),
             "text_midpoint": _v(e.dxf.get("text_midpoint", (0, 0, 0))),
             "text_override": e.dxf.get("text", ""), "dimstyle": e.dxf.get("dimstyle"),
             "geometry_block": e.dxf.get("geometry")}
        try:
            m = e.get_measurement()
            d["measurement"] = float(m) if not isinstance(m, Vec3) else _v(m)
        except Exception:
            d["measurement"] = None
    elif t == "LEADER":
        g = {"vertices": [_v(v) for v in e.vertices]}
    elif t == "MULTILEADER":
        lines = []
        try:
            for ld in e.context.leaders:
                for ll in ld.lines:
                    lines.append([_v(v) for v in ll.vertices])
        except AttributeError:
            pass
        g = {"leader_lines": lines}
    elif t == "INSERT":
        g = {"block": e.dxf.name, "insert": _v(e.dxf.insert),
             "scale": [e.dxf.get("xscale", 1.0), e.dxf.get("yscale", 1.0), e.dxf.get("zscale", 1.0)],
             "rotation": e.dxf.get("rotation", 0.0),
             "columns": e.dxf.get("column_count", 1), "rows": e.dxf.get("row_count", 1)}
        try:
            g["matrix"] = [list(r) for r in e.matrix44().rows()]
        except Exception:
            pass
    elif t == "VIEWPORT":
        vh = e.dxf.get("view_height", 0.0)
        g = {"center": _v(e.dxf.center), "width": e.dxf.width, "height": e.dxf.height,
             "view_center": _v(e.dxf.get("view_center_point", (0, 0, 0))), "view_height": vh,
             "id": e.dxf.get("id"), "frozen_layers": list(getattr(e, "frozen_layers", []) or [])}
        if vh:
            d["scale_paper_per_model"] = e.dxf.height / vh
    elif t in ("WIPEOUT", "IMAGE"):
        try:
            g = {"boundary": [_v(v) for v in e.boundary_path_wcs()]}
        except Exception:
            g = {}
    return g


def _common(e, layout_name: str, block: str | None) -> dict:
    return {
        "handle": e.dxf.handle, "type": e.dxftype(), "layer": dget(e, "layer", "0"),
        "layout": layout_name, "space": "MODEL" if layout_name == "Model" else (
            "BLOCK" if block else "PAPER"),
        "block": block,
        "color": dget(e, "color", 256), "true_color": dget(e, "true_color"),
        "linetype": dget(e, "linetype", "BYLAYER"), "lineweight": dget(e, "lineweight", -1),
        "ltscale": dget(e, "ltscale", 1.0), "invisible": bool(dget(e, "invisible", 0)),
        "thickness": dget(e, "thickness", 0.0),
        "normal": _v(dget(e, "extrusion", (0, 0, 1))),
    }


def _dimension_display_text(doc: Drawing, e) -> str | None:
    blk_name = e.dxf.get("geometry")
    if not blk_name or blk_name not in doc.blocks:
        return None
    parts = []
    for be in doc.blocks.get(blk_name):
        if be.dxftype() == "MTEXT":
            parts.append(be.text)
        elif be.dxftype() == "TEXT":
            parts.append(be.dxf.text)
    return "\n".join(parts) if parts else None


def _text_record(drawing_id: str, src: dict, raw: str, etype: str, extra: dict) -> dict:
    clean = clean_text(raw, etype)
    issues = assess(raw, clean)
    has_ar = any("؀" <= c <= "ۿ" for c in clean)
    has_lat = any(c.isascii() and c.isalpha() for c in clean)
    return {
        "id": f"{drawing_id}:T:{src['handle']}" + (f":{extra['tag']}" if extra.get("tag") else ""),
        "raw_text": raw, "clean_text": clean, "entity_type": etype,
        "scripts": [s for s, f in (("arabic", has_ar), ("latin", has_lat)) if f],
        "issues": [{"code": i.code, "detail": i.detail} for i in issues],
        "source": src, **extra,
    }


def extract(doc: Drawing, drawing_id: str, drawing_rel: str) -> ExtractionResult:
    cache = ezbbox.Cache()
    records: list[dict] = []
    block_records: list[dict] = []
    texts: list[dict] = []
    unsupported: list[dict] = []
    sanity: dict[str, list[dict]] = defaultdict(list)
    type_counter: Counter = Counter()
    dup_index: dict[str, list[str]] = defaultdict(list)
    z_values: list[float] = []

    def src_of(rec: dict) -> dict:
        return {"drawing_id": drawing_id, "drawing": drawing_rel, "handle": rec["handle"],
                "layer": rec["layer"], "layout": rec["layout"], "block": rec["block"]}

    def handle_entity(e, layout_name: str, block: str | None, sink: list[dict]) -> None:
        t = e.dxftype()
        fact = _common(e, layout_name, block)
        derived: dict = {}
        flags: list[str] = []
        support = "SUPPORTED" if t in SUPPORTED else ("PARTIAL" if t in PARTIAL else "UNSUPPORTED")
        try:
            fact["geometry"] = _geometry(e, derived, flags) if support == "SUPPORTED" else {}
        except Exception as exc:
            fact["geometry"] = {}
            flags.append("GEOMETRY_EXTRACTION_ERROR")
            derived["error"] = repr(exc)
        bb = _bbox(e, cache) if t not in ("XLINE", "RAY") else None
        derived["bbox"] = bb
        if bb is None and t not in ("XLINE", "RAY", "VIEWPORT"):
            if t == "INSERT" and doc.blocks.get(e.dxf.name) is not None and \
                    doc.blocks.get(e.dxf.name).block.dxf.get("flags", 0) & 4:
                derived["bbox_note"] = "XREF insert: content lives in the referenced drawing"
            elif support == "SUPPORTED" and t not in ("TEXT", "MTEXT", "ATTDEF") or support != "SUPPORTED":
                derived["bbox_note"] = "bounding box not derivable"
        coords = []
        for k in ("start", "end", "center", "insert", "location", "defpoint"):
            if k in fact["geometry"]:
                coords.extend(fact["geometry"][k])
        if bb:
            coords.extend(bb)
        if coords and not _finite(coords):
            flags.append("NAN_OR_INF_COORDINATE")
        elif coords and max(abs(c) for c in coords) > EXTREME_COORD:
            flags.append("EXTREME_COORDINATE")
        if bb:
            z_values.append(bb[2])
            z_values.append(bb[5])
        rec = {"id": f"{drawing_id}:{fact['handle']}", "cad_fact": fact,
               "derived_geometry": derived, "support": support, "flags": flags}
        rec["source"] = src_of(fact)
        sink.append(rec)
        type_counter[t] += 1
        for f in flags:
            sanity[f].append({"handle": fact["handle"], "type": t, "layer": fact["layer"],
                              "layout": layout_name, "block": block})
        # duplicate geometry: same type+layer+rounded geometry
        if fact["geometry"] and t not in ("VIEWPORT",):
            sig = hashlib.sha1(repr((t, fact["layer"], _round(fact["geometry"]))).encode()).hexdigest()
            dup_index[sig].append(fact["handle"])
        if support != "SUPPORTED":
            unsupported.append(_unsupported(e, fact, bb, support, drawing_rel))
        # texts
        src = src_of(fact)
        if t in ("TEXT", "ATTDEF"):
            texts.append(_text_record(drawing_id, src, e.dxf.get("text", ""), t,
                                      {"tag": e.dxf.get("tag") if t == "ATTDEF" else None,
                                       "style": e.dxf.get("style"), "height": e.dxf.get("height"),
                                       "insert": _v(e.dxf.insert), "scope": "block_definition" if block else "layout"}))
        elif t == "MTEXT":
            texts.append(_text_record(drawing_id, src, e.text, t,
                                      {"style": e.dxf.get("style"), "height": e.dxf.get("char_height"),
                                       "insert": _v(e.dxf.insert), "scope": "block_definition" if block else "layout"}))
        elif t in ("DIMENSION", "ARC_DIMENSION", "LARGE_RADIAL_DIMENSION"):
            shown = _dimension_display_text(doc, e)
            raw = shown if shown is not None else e.dxf.get("text", "")
            texts.append(_text_record(drawing_id, src, raw, "DIMENSION",
                                      {"measurement": derived.get("measurement"),
                                       "text_override": e.dxf.get("text", ""),
                                       "text_source": "rendered dimension block" if shown is not None
                                       else "override text (no rendered block)",
                                       "insert": _v(e.dxf.get("text_midpoint", (0, 0, 0))),
                                       "scope": "block_definition" if block else "layout"}))
        elif t == "MULTILEADER":
            raw = ""
            try:
                raw = e.context.mtext.default_content if e.context.mtext else ""
            except AttributeError:
                pass
            texts.append(_text_record(drawing_id, src, raw, "MULTILEADER",
                                      {"scope": "block_definition" if block else "layout"}))
        elif t == "INSERT":
            attribs = []
            for a in e.attribs:
                araw = a.dxf.get("text", "")
                asrc = {**src, "handle": a.dxf.handle, "parent_handle": fact["handle"]}
                tr = _text_record(drawing_id, asrc, araw, "ATTRIB",
                                  {"tag": a.dxf.tag, "block": e.dxf.name,
                                   "insert": _v(a.dxf.insert), "style": a.dxf.get("style"),
                                   "height": a.dxf.get("height"),
                                   "scope": "block_definition" if block else "layout"})
                texts.append(tr)
                attribs.append({"tag": a.dxf.tag, "raw_value": araw, "clean_value": tr["clean_text"],
                                "handle": a.dxf.handle})
            fact["attributes"] = attribs
        elif t == "ACAD_TABLE":
            bname = e.dxf.get("block_name")
            if bname and bname in doc.blocks:
                for be in doc.blocks.get(bname):
                    if be.dxftype() in ("MTEXT", "TEXT"):
                        raw = be.text if be.dxftype() == "MTEXT" else be.dxf.text
                        texts.append(_text_record(drawing_id, {**src, "cell_handle": be.dxf.handle},
                                                  raw, be.dxftype(), {"scope": "table_cell"}))

    for lay in doc.layouts:
        for e in lay:
            handle_entity(e, lay.name, None, records)
    layout_blocks = {lay.block_record_name.lower() for lay in doc.layouts}
    for blk in doc.blocks:
        if blk.name.lower() in layout_blocks:
            continue
        if blk.block is not None and blk.block.dxf.get("flags", 0) & 4:
            continue  # XREF definitions hold no geometry in the host
        if blk.name.startswith("*D") or blk.name.startswith("*T"):
            # dimension / table renderings: geometry derived from their owner
            continue
        for e in blk:
            handle_entity(e, "*BLOCK*", blk.name, block_records)

    # unexpected Z in a predominantly 2D drawing
    if z_values:
        flat = sum(1 for z in z_values if abs(z) < ZERO_TOL) / len(z_values)
        if flat > 0.95:
            for rec in records:
                bb = rec["derived_geometry"].get("bbox")
                if bb and (abs(bb[2]) > ZERO_TOL or abs(bb[5]) > ZERO_TOL):
                    rec["flags"].append("UNEXPECTED_Z")
                    sanity["UNEXPECTED_Z"].append({"handle": rec["cad_fact"]["handle"],
                                                   "type": rec["cad_fact"]["type"],
                                                   "layer": rec["cad_fact"]["layer"],
                                                   "layout": rec["cad_fact"]["layout"], "block": None})
    # distant entities (relative to the robust extent of model space)
    _flag_distant(records, sanity)
    dups = [hs for hs in dup_index.values() if len(hs) > 1]
    for hs in dups:
        sanity["DUPLICATE_GEOMETRY"].append({"handles": hs})

    stats = {
        "layout_entities": len(records), "block_definition_entities": len(block_records),
        "type_counts": dict(type_counter), "texts": len(texts), "unsupported": len(unsupported),
        "sanity_counts": {k: len(v) for k, v in sanity.items()},
    }
    return ExtractionResult(records, block_records, texts, unsupported, stats, dict(sanity))


def _round(o, nd: int = 6):
    if isinstance(o, float):
        return round(o, nd)
    if isinstance(o, (list, tuple)):
        return [_round(x, nd) for x in o]
    if isinstance(o, dict):
        return {k: _round(v, nd) for k, v in sorted(o.items())}
    return o


def robust_core(records: list[dict], layout: str = "Model") -> tuple | None:
    """Union of bboxes of entities whose centres lie in the 5-95 percentile
    box of all centres (expanded by 10 %).  Distant outliers are excluded."""
    items = []
    for r in records:
        bb = r["derived_geometry"].get("bbox")
        if bb and r["cad_fact"]["layout"] == layout:
            items.append(((bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2, bb))
    if not items:
        return None
    xs = sorted(i[0] for i in items)
    ys = sorted(i[1] for i in items)
    n = len(xs)
    lo_x, hi_x = xs[int(n * 0.05)], xs[max(int(n * 0.95) - 1, 0)]
    lo_y, hi_y = ys[int(n * 0.05)], ys[max(int(n * 0.95) - 1, 0)]
    mx, my = 0.1 * (hi_x - lo_x), 0.1 * (hi_y - lo_y)
    sel = [bb for x, y, bb in items if lo_x - mx <= x <= hi_x + mx and lo_y - my <= y <= hi_y + my]
    if not sel:
        return None
    return ((min(b[0] for b in sel), min(b[1] for b in sel)),
            (max(b[3] for b in sel), max(b[4] for b in sel)))


def _flag_distant(records: list[dict], sanity: dict) -> None:
    centers = []
    for r in records:
        bb = r["derived_geometry"].get("bbox")
        if bb and r["cad_fact"]["layout"] == "Model":
            centers.append(((bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2, r))
    if len(centers) < 5:
        return
    xs = sorted(c[0] for c in centers)
    ys = sorted(c[1] for c in centers)
    n = len(xs)
    lo_x, hi_x = xs[int(n * 0.05)], xs[int(n * 0.95) - 1]
    lo_y, hi_y = ys[int(n * 0.05)], ys[int(n * 0.95) - 1]
    span = max(hi_x - lo_x, hi_y - lo_y, 1.0)
    for x, y, r in centers:
        dx = max(lo_x - x, 0, x - hi_x)
        dy = max(lo_y - y, 0, y - hi_y)
        if max(dx, dy) > 100 * span:
            r["flags"].append("DISTANT_ENTITY")
            sanity["DISTANT_ENTITY"].append({"handle": r["cad_fact"]["handle"],
                                             "type": r["cad_fact"]["type"],
                                             "layer": r["cad_fact"]["layer"], "layout": "Model",
                                             "block": None, "distance_in_spans": max(dx, dy) / span})


def _unsupported(e, fact: dict, bb, support: str, drawing_rel: str) -> dict:
    t = e.dxftype()
    proxy_bbox = None
    proxy_note = None
    if t in PROXY or support == "UNSUPPORTED":
        try:
            ves = list(e.virtual_entities()) if hasattr(e, "virtual_entities") else []
            if ves:
                pb = ezbbox.extents(ves)
                if pb.has_data:
                    proxy_bbox = [pb.extmin.x, pb.extmin.y, pb.extmin.z,
                                  pb.extmax.x, pb.extmax.y, pb.extmax.z]
                proxy_note = f"{len(ves)} proxy graphic primitives decoded"
            else:
                proxy_note = "no proxy graphics available"
        except Exception as exc:
            proxy_note = f"proxy graphics not decodable: {exc!r}"
    reason = {
        "PARTIAL": "geometry stored as ACIS solid/surface data; facts kept, measurements need a solid-modelling kernel",
        "UNSUPPORTED": "object class has no interpreter in this software (custom/third-party/proxy object)",
    }[support]
    cls = None
    try:
        doc = e.doc
        if doc is not None and t in doc.classes.classes:
            c = doc.classes.classes[t]
            cls = {"dxf_name": c.dxf.name, "cpp_class": c.dxf.cpp_class_name, "app": c.dxf.app_name}
    except Exception:
        pass
    return {"status": "UNSUPPORTED_OBJECT" if support == "UNSUPPORTED" else "PARTIALLY_SUPPORTED",
            "object_class": t, "class_info": cls, "handle": fact["handle"], "layer": fact["layer"],
            "layout": fact["layout"], "block": fact["block"], "bbox": bb or proxy_bbox,
            "proxy_graphics": proxy_note, "reason": reason, "drawing": drawing_rel}
