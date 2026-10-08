#!/usr/bin/env python3
"""takeoff_boq.py — quantity takeoff from a CAD AI Preprocessor _AI_PROJECT.

Reads the verified JSON outputs (entities, texts, xref graph) and produces an
Excel BoQ: Concrete m3, Rebar by diameter (kg/m = d^2/162), Formwork m2,
Block counts, and a Review sheet holding every inference and every quantity
that could not be classified.

Usage:
    python takeoff_boq.py <path/to/<project>_AI_PROJECT> [--out BoQ.xlsx]
        [--rebar-radius MM] [--default-thickness MM]
        [--rebar-layer-regex RE] [--concrete-layer-regex RE]
        [--all-space] [--derive-spacing-count]

Exit codes: 0 ok, 2 bad input, 3 nothing processed.
Requires: openpyxl. All quantities internally in drawing units (mm expected).
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

MM_PER_UNIT = {"mm": 1.0, "millimeter": 1.0, "millimeters": 1.0,
               "cm": 10.0, "centimeter": 10.0, "m": 1000.0, "meter": 1000.0,
               "in": 25.4, "inch": 25.4, "inches": 25.4,
               "ft": 304.8, "foot": 304.8, "feet": 304.8}

DEFAULT_REBAR_LAYER = r"(?i)(rebar|reinforc|reinf|steel|st[-_])"
DEFAULT_CONCRETE_LAYER = r"(?i)(^s[-_]|conc|rc\b|r\.c|struct)"

# --- annotation parsing -----------------------------------------------------

# diameter + optional spacing:  Ø12@200  Φ10-150  ⌀8@100/200
RE_DIAM_SPACING = re.compile(
    r"[ØΦφø⌀]\s?(\d{1,2}(?:\.\d+)?)\s*(?:@|@@|\-|–| to )\s*(\d{2,4})")
# explicit count:  4Ø16  4 x Ø16  4XΦ16
RE_COUNT_DIAM = re.compile(r"(\d{1,3})\s*[xX×]?\s*[ØΦφø⌀]\s?(\d{1,2}(?:\.\d+)?)")
# T/Y designation:  T12@150  Y10-200  T12
RE_TY = re.compile(r"\b([TY])\s?(\d{1,2}(?:\.\d+)?)\s*(?:@|@@|\-|–)?\s*(\d{2,4})?")
# explicit diameter wording:  12 DIA  Ø12mm
RE_DIA_WORD = re.compile(r"(\d{1,2}(?:\.\d+)?)\s?(?:MM\s?)?(?:DIA\b|DIAMETER)")
# thickness:  t=250  t = 250mm  250mm THK  250 THICK  WALL t=250
RE_THICK = re.compile(
    r"(?:\bt\s?=\s?(\d{2,4}))|(?:(\d{2,4})\s?mm\s?(?:THK|THICK))|"
    r"(?:(\d{2,4})\s?(?:THK|THICK)\b)|(?:\bt\s?=\s?(\d{2,4})\s?mm)")


def parse_bar_annotation(text: str):
    """Return list of (diameter_mm, spacing_mm|None, count|int, evidence)."""
    if not text:
        return []
    t = text.replace("Φ", "Ø").replace("φ", "Ø").replace("ø", "Ø").replace("⌀", "Ø")
    out = []
    for m in RE_DIAM_SPACING.finditer(t):
        out.append((float(m.group(1)), float(m.group(2)), 1, m.group(0)))
    for m in RE_COUNT_DIAM.finditer(t):
        out.append((float(m.group(2)), None, int(m.group(1)), m.group(0)))
    for m in RE_TY.finditer(t):
        if m.group(2) and not any(m.group(2) in (a[0],) for a in []):
            spc = float(m.group(3)) if m.group(3) else None
            out.append((float(m.group(2)), spc, 1, m.group(0)))
    for m in RE_DIA_WORD.finditer(t):
        out.append((float(m.group(1)), None, 1, m.group(0)))
    # de-dup by evidence string, keep first
    seen, uniq = set(), []
    for a in out:
        if a[3] not in seen:
            seen.add(a[3])
            uniq.append(a)
    return uniq


def parse_thickness(text: str):
    if not text:
        return None
    m = RE_THICK.search(text)
    if m:
        val = next((g for g in m.groups() if g), None)
        if val:
            return float(val)
    return None


def kg_per_m(diameter_mm: float) -> float:
    """Plain round bar: kg/m = d^2/162 (d in mm)."""
    return diameter_mm * diameter_mm / 162.0


def dist2(a, b):
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2


def ent_pos(rec):
    """A representative 2D point for an entity, for text association."""
    g = rec["cad_fact"].get("geometry", {})
    for k in ("start", "end", "center", "insert", "location", "defpoint"):
        v = g.get(k)
        if isinstance(v, (list, tuple)) and len(v) >= 2 and v[0] is not None:
            return (float(v[0]), float(v[1]))
    bb = rec.get("derived_geometry", {}).get("bbox")
    if bb and bb[0] is not None:
        return ((bb[0] + bb[3]) / 2.0, (bb[1] + bb[4]) / 2.0)
    return None


# --- project loading --------------------------------------------------------

class Project:
    def __init__(self, root: Path):
        self.root = root
        idx_path = root / "03_JSON" / "index.json"
        if not idx_path.exists():
            sys.exit(f"not a _AI_PROJECT folder: {idx_path} missing")
        self.index = json.loads(idx_path.read_text(encoding="utf-8"))
        self.readiness = {}
        rd = root / "00_MANIFEST" / "AI_READINESS.json"
        if rd.exists():
            self.readiness = json.loads(rd.read_text(encoding="utf-8"))
        self.dupe_groups = []  # groups of rel paths with identical content
        man = root / "00_MANIFEST" / "project_manifest.json"
        if man.exists():
            try:
                dups = json.loads(man.read_text(encoding="utf-8")).get("duplicates", {})
                self.dupe_groups = dups.get("identical_content_different_names", [])
            except Exception:
                pass
        self.xref_block_names = {}  # drawing_id -> set of xref-dependent block names
        xd = root / "06_XREF" / "xref_definitions.json"
        if xd.exists():
            try:
                defs = json.loads(xd.read_text(encoding="utf-8")).get("definitions", [])
                for d in defs:
                    self.xref_block_names.setdefault(d.get("host_file_id"), set()).update(
                        n for n in (d.get("xref_name"),) if n)
            except Exception:
                pass

    def drawings(self):
        for d in self.index.get("drawings", []):
            yield d

    def load_chunks(self, drawing_json_rel: str):
        """Yield entity records for one drawing."""
        dj = self.root / drawing_json_rel
        if not dj.exists():
            return
        for cf in sorted((dj.parent / "chunks").glob("*.json")):
            try:
                chunk = json.loads(cf.read_text(encoding="utf-8"))
            except Exception:
                continue
            for rec in chunk.get("entities", []):
                yield rec

    def load_texts(self, texts_rel: str):
        tp = self.root / texts_rel
        if not tp.exists():
            return []
        try:
            return json.loads(tp.read_text(encoding="utf-8")).get("texts", [])
        except Exception:
            return []


# --- takeoff ----------------------------------------------------------------

USABLE_STATUS = {"VERIFIED", "VERIFIED_WITH_WARNINGS"}
REV_SUFFIX = re.compile(r"^(?P<base>.+?)[_ ]Rev(?P<rev>[A-Za-z0-9]+)$", re.IGNORECASE)


def revision_groups(drawings):
    """Group drawing names that differ only by a _RevX suffix."""
    groups = {}
    for d in drawings:
        m = REV_SUFFIX.match(Path(d.get("drawing", "")).stem)
        if m:
            groups.setdefault(m.group("base").lower(), []).append(d)
    return {b: ds for b, ds in groups.items() if len(ds) > 1}


def superseded(drawings, review):
    """Return ids of all but the highest revision in each revision group."""
    excluded = set()
    for base, ds in revision_groups(drawings).items():
        def rank(d):
            m = REV_SUFFIX.match(Path(d.get("drawing", "")).stem)
            r = m.group("rev")
            return (0, float(r)) if r.isdigit() else (1, ord(r.upper()[0]))
        winner = max(ds, key=rank)
        for d in ds:
            if d is not winner:
                excluded.add(d.get("drawing_id"))
                review.append({"drawing": d.get("drawing"),
                               "kind": "superseded revision",
                               "detail": f"excluded; {winner.get('drawing')} "
                                         f"counted instead",
                               "evidence": d.get("drawing")})
    return excluded


def takeoff(proj: Project, args, review):
    rebar_layer = re.compile(args.rebar_layer_regex)
    concrete_layer = re.compile(args.concrete_layer_regex)

    rebar_rows, concrete_rows, formwork_rows, block_counts = [], [], [], {}
    totals = {"concrete_m3": 0.0, "formwork_m2": 0.0, "rebar_kg": 0.0}
    excluded_ids = superseded(list(proj.drawings()), review)
    rel_to_id = {d.get("drawing"): d.get("drawing_id") for d in proj.drawings()}
    for group in proj.dupe_groups:
        keep = next((rel_to_id[g] for g in group if g in rel_to_id), None)
        for g in group:
            gid = rel_to_id.get(g)
            if gid and gid != keep:
                excluded_ids.add(gid)
                review.append({"drawing": g, "kind": "identical duplicate",
                               "detail": "excluded; identical content to a counted "
                                         "drawing",
                               "evidence": g})


    for d in proj.drawings():
        did = d.get("drawing_id")
        name = d.get("drawing", did)
        status = d.get("status")
        units = (d.get("units") or "unitless").lower()
        if units not in MM_PER_UNIT:
            review.append({"drawing": name, "kind": "units",
                           "detail": f"unknown units '{d.get('units')}' — assumed mm",
                           "evidence": name})
            scale = 1.0
        else:
            scale = MM_PER_UNIT[units]
        if did in excluded_ids:
            continue  # already has a specific review row (duplicate/superseded)
        if status not in USABLE_STATUS:
            review.append({"drawing": name, "kind": "drawing not counted",
                           "detail": f"status={status}; excluded from takeoff",
                           "evidence": name})
            continue
        if status == "VERIFIED_WITH_WARNINGS":
            review.append({"drawing": name, "kind": "verified with warnings",
                           "detail": "counted; see 08_QA stage reports for the warnings",
                           "evidence": name})

        texts = proj.load_texts(d["texts"])
        anns = []   # (x, y, bars, thickness, raw)
        for t in texts:
            ct = t.get("clean_text") or ""
            bars = parse_bar_annotation(ct)
            thk = parse_thickness(ct)
            ins = t.get("insert")
            if (bars or thk) and ins:
                anns.append((float(ins[0]), float(ins[1]), bars, thk, ct))

        xref_blocks = proj.xref_block_names.get(did, set())
        for rec in proj.load_chunks(d["drawing_json"]):
            cf = rec["cad_fact"]
            space = cf.get("space")
            if space == "PAPER" and not args.all_space:
                continue
            if space == "BLOCK":
                continue  # block definitions are counted via their INSERTs
            blk = cf.get("block")
            if blk and (blk in xref_blocks or blk.startswith("XR|")
                        or blk.startswith("XREF|")):
                continue  # xref-owned content: counted in the child drawing
            etype = cf.get("type", "")
            layer = cf.get("layer") or ""
            dg = rec.get("derived_geometry", {})
            length = dg.get("length")
            area = dg.get("area")
            handle = cf.get("handle")
            pos = ent_pos(rec)

            if etype == "INSERT":
                if blk and not (blk in xref_blocks or blk.startswith("XR|")
                                or blk.startswith("XREF|")):
                    per_dwg = block_counts.setdefault(name, {})
                    per_dwg[blk] = per_dwg.get(blk, 0) + 1
                continue

            # --- linear entities on rebar-ish layers ---
            is_rebar_layer = bool(rebar_layer.search(layer))
            if is_rebar_layer and length and pos:
                matched = nearest_ann(pos, anns, args.rebar_radius, want_bars=True)
                if matched:
                    bars = matched[0]
                    for (dia, spacing, count, evtxt) in bars:
                        n = count
                        if spacing and args.derive_spacing_count:
                            bb = dg.get("bbox")
                            if bb and bb[0] is not None:
                                span = max(bb[3] - bb[0], bb[4] - bb[1])
                                n = max(1, math.floor(span / spacing))
                                review.append({"drawing": name, "kind": "spacing count",
                                               "detail": f"{evtxt}: count={n} from span/spacing",
                                               "evidence": f"handle {handle}"})
                        m_len = length * scale / 1000.0
                        kg = m_len * n * kg_per_m(dia)
                        rebar_rows.append({
                            "drawing": name, "handle": handle, "layer": layer,
                            "diameter_mm": dia, "spacing_mm": spacing, "count": n,
                            "bar_length_m": round(m_len, 3),
                            "total_m": round(m_len * n, 3), "kg": round(kg, 1),
                            "evidence": evtxt})
                        totals["rebar_kg"] += kg
                else:
                    m_len = length * scale / 1000.0
                    review.append({"drawing": name, "kind": "unclassified steel",
                                   "detail": f"{m_len:.2f} m of bar length, Ø unknown "
                                             f"({etype} on layer '{layer}')",
                                   "evidence": f"handle {handle}"})
                continue

            # --- closed areas: concrete + formwork ---
            # --- closed areas: concrete + formwork ---
            if area:
                perim_len = length
                if perim_len is None and etype == "CIRCLE" and dg.get("radius"):
                    perim_len = 2 * math.pi * dg["radius"]
                is_conc = bool(concrete_layer.search(layer))
                if is_conc:
                    matched = nearest_ann(pos, anns, args.rebar_radius,
                                          want_bars=False, want_thk=True)
                    thk = matched[1] if matched else None
                    thk_src = matched[2] if matched else None
                    if thk is None and args.default_thickness:
                        thk = args.default_thickness
                        thk_src = "--default-thickness"
                    area_m2 = area * scale * scale / 1e6
                    perim = (perim_len or 0.0) * scale / 1000.0
                    row = {"drawing": name, "handle": handle, "layer": layer,
                           "area_m2": round(area_m2, 3),
                           "perimeter_m": round(perim, 3),
                           "thickness_mm": thk,
                           "thickness_source": thk_src}
                    if thk:
                        row["volume_m3"] = round(area_m2 * thk / 1000.0, 3)
                        row["form_sides_m2"] = round(perim * thk / 1000.0, 3)
                        row["form_soffit_m2"] = round(area_m2, 3)
                        totals["concrete_m3"] += row["volume_m3"]
                        totals["formwork_m2"] += (row["form_sides_m2"]
                                                  + row["form_soffit_m2"])
                    else:
                        review.append({"drawing": name, "kind": "no thickness",
                                       "detail": f"closed area {area_m2:.2f} m² on "
                                                 f"'{layer}' — no volume computed",
                                       "evidence": f"handle {handle}"})
                    concrete_rows.append(row)

    return rebar_rows, concrete_rows, block_counts, totals


def nearest_ann(pos, anns, radius, want_bars=False, want_thk=False):
    """Nearest matching annotation as (bars, thickness, raw_text), or None."""
    best, best_d = None, radius * radius
    for (x, y, bars, thk, raw) in anns:
        if want_bars and not bars:
            continue
        if want_thk and thk is None:
            continue
        dd = dist2(pos, (x, y))
        if dd <= best_d:
            best, best_d = (bars, thk, raw), dd
    return best


# --- excel output -----------------------------------------------------------

def write_excel(out_path, proj_name, verdict, n_ok, n_fail,
                rebar_rows, concrete_rows, block_counts, totals, review):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    bold = Font(bold=True)

    def sheet(title, cols, rows):
        ws = wb.create_sheet(title)
        ws.append(cols)
        for c in ws[1]:
            c.font = bold
        for r in rows:
            ws.append([r.get(c.replace(" ", "_").lower(), "") for c in cols])
        for i, col in enumerate(cols, 1):
            width = max([len(col)] + [len(str(r.get(col.replace(' ', '_').lower(), ''))) for r in rows]) + 2
            ws.column_dimensions[get_column_letter(i)].width = min(width, 42)
        ws.freeze_panes = "A2"
        return ws

    # Summary
    ws = wb.active
    ws.title = "Summary"
    ws.append(["BILL OF QUANTITIES — DRAFT FROM CAD TAKEOFF"]); ws["A1"].font = Font(bold=True, size=14)
    ws.append(["Project", proj_name]); ws.append(["Verdict", verdict])
    ws.append(["Drawings counted", n_ok]); ws.append(["Drawings excluded", n_fail])
    ws.append([])
    ws.append(["Concrete total, m³", round(totals["concrete_m3"], 2)])
    ws.append(["Formwork total, m²", round(totals["formwork_m2"], 2)])
    ws.append(["Rebar total, kg", round(totals["rebar_kg"], 1)])
    ws.append(["Rebar total, ton", round(totals["rebar_kg"] / 1000.0, 3)])
    ws.append([])
    by_dia = {}
    for r in rebar_rows:
        by_dia.setdefault(r["diameter_mm"], {"m": 0.0, "kg": 0.0})
        by_dia[r["diameter_mm"]]["m"] += r["total_m"]
        by_dia[r["diameter_mm"]]["kg"] += r["kg"]
    ws.append(["Rebar by diameter"]); ws.cell(ws.max_row, 1).font = bold
    ws.append(["Ø mm", "total m", "kg"])
    for dia in sorted(by_dia):
        ws.append([dia, round(by_dia[dia]["m"], 1), round(by_dia[dia]["kg"], 1)])
    ws.append([])
    ws.append(["Review items", len(review)])
    ws.cell(ws.max_row, 1).font = bold
    by_kind = {}
    for r in review:
        by_kind[r["kind"]] = by_kind.get(r["kind"], 0) + 1
    for kind in sorted(by_kind):
        ws.append([f"  {kind}", by_kind[kind]])
    ws.append([])
    ws.append(["NOTE: classification (diameter/thickness/element) is rule-based; "
               "check the Review sheet."])
    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 46

    rcols = ["drawing", "handle", "layer", "diameter_mm", "spacing_mm", "count",
             "bar_length_m", "total_m", "kg", "evidence"]
    sheet("Concrete", ["drawing", "handle", "layer", "area_m2", "perimeter_m",
                       "thickness_mm", "thickness_source", "volume_m3"],
          concrete_rows)
    sheet("Rebar", rcols, rebar_rows)

    fw_rows = [{"drawing": r["drawing"], "handle": r["handle"], "layer": r["layer"],
                "sides_m2": r.get("form_sides_m2", ""),
                "soffit_m2": r.get("form_soffit_m2", ""),
                "total_m2": (round(r["form_sides_m2"] + r["form_soffit_m2"], 3)
                             if r.get("form_sides_m2") else "")}
               for r in concrete_rows if r.get("thickness_mm")]
    sheet("Formwork", ["drawing", "handle", "layer", "sides_m2", "soffit_m2",
                       "total_m2"], fw_rows)

    blk_rows = [{"drawing": dn, "block": b, "count": c}
                for dn, blocks in block_counts.items() for b, c in
                sorted(blocks.items(), key=lambda kv: -kv[1])]
    sheet("Blocks", ["drawing", "block", "count"], blk_rows)
    sheet("Review", ["drawing", "kind", "detail", "evidence"], review)

    wb.save(out_path)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("ai_project", type=Path)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--rebar-radius", type=float, default=2000.0,
                    help="association radius, drawing units (mm)")
    ap.add_argument("--default-thickness", type=float, default=None)
    ap.add_argument("--rebar-layer-regex", default=DEFAULT_REBAR_LAYER)
    ap.add_argument("--concrete-layer-regex", default=DEFAULT_CONCRETE_LAYER)
    ap.add_argument("--all-space", action="store_true",
                    help="include PAPER space (default: model space only)")
    ap.add_argument("--derive-spacing-count", action="store_true",
                    help="derive bar count from span/spacing (adds a review note)")
    args = ap.parse_args()

    proj = Project(args.ai_project)
    review = []
    rebar, conc, blocks, totals = takeoff(proj, args, review)

    verdict = (proj.readiness.get("verdict")
               or proj.readiness.get("status") or "unknown")
    drawings = list(proj.drawings())
    n_ok = sum(1 for d in drawings if d.get("status") in USABLE_STATUS)
    n_fail = len(drawings) - n_ok
    out = args.out or args.ai_project.parent / "BoQ.xlsx"
    write_excel(out, args.ai_project.name, verdict, n_ok, n_fail,
                rebar, conc, blocks, totals, review)

    print(f"BoQ written: {out}")
    print(f"  verdict        : {verdict}")
    print(f"  drawings       : {n_ok} counted, {n_fail} excluded")
    print(f"  concrete       : {totals['concrete_m3']:.2f} m3")
    print(f"  formwork       : {totals['formwork_m2']:.2f} m2")
    print(f"  rebar          : {totals['rebar_kg']:.1f} kg "
          f"({totals['rebar_kg']/1000.0:.3f} ton)")
    print(f"  review items   : {len(review)}")
    if review:
        by_kind = {}
        for r in review:
            by_kind[r["kind"]] = by_kind.get(r["kind"], 0) + 1
        for kind in sorted(by_kind):
            print(f"    {by_kind[kind]:3d} × {kind}")


if __name__ == "__main__":
    main()
