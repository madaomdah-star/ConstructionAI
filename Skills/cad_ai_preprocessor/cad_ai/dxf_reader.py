"""DXF parsing (ezdxf) and the DXF-side facts used for fidelity checks.

The DXF is never trusted just because AutoCAD wrote it: it is parsed,
audited, and its contents are summarised in the same shape as the DWG
probe (:class:`cad_ai.acad_session.DwgFacts`) so the two can be compared
handle-by-handle.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import ezdxf
from ezdxf import recover
from ezdxf.document import Drawing

REQUIRED_SECTIONS = ("HEADER", "TABLES", "BLOCKS", "ENTITIES", "OBJECTS")
MIN_DXF_BYTES = 2048

TEXT_TYPES = {"TEXT", "MTEXT", "ATTDEF", "DIMENSION", "MULTILEADER"}


_TAG_CODES = {"layer": 8, "color": 62, "linetype": 6, "lineweight": 370, "handle": 5}


def dget(e, key: str, default=None):
    """Attribute access that never raises.

    Entities of unknown/custom classes (ezdxf DXFTagStorage) expose no
    typed attributes; common ones are then read from the raw AcDbEntity
    group codes so such objects are still traceable.
    """
    try:
        if e.dxf.is_supported(key):
            return e.dxf.get(key, default)
    except Exception:
        pass
    code = _TAG_CODES.get(key)
    xt = getattr(e, "xtags", None)
    if code is not None and xt is not None:
        try:
            if code == 5:
                return e.dxf.handle
            sub = xt.get_subclass("AcDbEntity")
            return sub.get_first_value(code, default)
        except Exception:
            return default
    return default


def norm_text(s: str | None) -> str:
    """Same normalisation the LISP probe applies (tab/CR/LF -> space)."""
    if s is None:
        return ""
    return s.replace("\t", " ").replace("\n", " ").replace("\r", " ")


@dataclass
class DxfReadResult:
    path: Path
    doc: Drawing | None
    ok: bool
    size_bytes: int
    is_ascii: bool
    sections_found: list[str]
    recovered: bool = False
    read_error: str | None = None
    audit_errors: list[str] = field(default_factory=list)
    audit_fixes: list[str] = field(default_factory=list)


def _sections_present(path: Path) -> tuple[list[str], bool]:
    """Scan the raw DXF for SECTION names and confirm it is ASCII DXF."""
    found: list[str] = []
    with open(path, "rb") as fh:
        head = fh.read(22)
        if head.startswith(b"AutoCAD Binary DXF"):
            return [], False
    prev2 = prev1 = None
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            s = line.strip()
            if prev2 == "SECTION" and prev1 == "2":
                found.append(s)
            prev2, prev1 = prev1, s
    return found, True


def read_dxf(path: Path) -> DxfReadResult:
    path = Path(path)
    if not path.is_file():
        return DxfReadResult(path, None, False, 0, False, [], read_error="DXF file does not exist")
    size = path.stat().st_size
    sections, is_ascii = _sections_present(path)
    res = DxfReadResult(path, None, False, size, is_ascii, sections)
    if size < MIN_DXF_BYTES:
        res.read_error = f"DXF smaller than sanity threshold ({size} < {MIN_DXF_BYTES} bytes)"
        return res
    if not is_ascii:
        res.read_error = "DXF is binary; the AI dataset requires ASCII DXF"
        return res
    try:
        doc = ezdxf.readfile(path)
    except ezdxf.DXFStructureError as exc:
        try:
            doc, auditor = recover.readfile(path)
            res.recovered = True
            res.read_error = f"strict parse failed ({exc}); recovered in recover mode"
            res.audit_errors = [str(e.message) for e in auditor.errors]
            res.audit_fixes = [str(f.message) for f in auditor.fixes]
        except Exception as exc2:  # unreadable even in recover mode
            res.read_error = f"DXF unreadable: {exc!r}; recover failed: {exc2!r}"
            return res
    except Exception as exc:
        res.read_error = f"DXF unreadable: {exc!r}"
        return res
    if not res.recovered:
        auditor = doc.audit()
        res.audit_errors = [str(e.message) for e in auditor.errors]
        res.audit_fixes = [str(f.message) for f in auditor.fixes]
    res.doc = doc
    missing = [s for s in REQUIRED_SECTIONS if s not in sections]
    res.ok = not missing
    if missing:
        res.read_error = (res.read_error + "; " if res.read_error else "") + \
            f"required sections missing: {missing}"
    return res


@dataclass
class DxfFacts:
    header: dict
    layers: list[dict]
    styles: list[dict]
    blocks: list[dict]
    layouts: list[dict]
    entities: list[dict]
    texts: dict[str, dict]
    attribs: list[dict]
    inserts: list[dict]

    def type_counts(self, layout: str | None = None) -> dict[str, int]:
        out: dict[str, int] = {}
        for e in self.entities:
            if layout is None or e["layout"] == layout:
                out[e["type"]] = out.get(e["type"], 0) + 1
        return out


def _mtext_raw(e) -> str:
    return e.text  # ezdxf joins the 3-chunks and the 1-group


def text_of(e) -> str | None:
    t = e.dxftype()
    if t in ("TEXT", "ATTDEF", "ATTRIB"):
        return e.dxf.get("text", "")
    if t == "MTEXT":
        return _mtext_raw(e)
    if t == "DIMENSION":
        return e.dxf.get("text", "")
    if t == "MULTILEADER":
        try:
            return e.context.mtext.default_content if e.context.mtext else ""
        except AttributeError:
            return ""
    return None


def collect_facts(doc: Drawing) -> DxfFacts:
    hdr = doc.header
    header = {
        "ACADVER": hdr.get("$ACADVER"), "INSUNITS": hdr.get("$INSUNITS", 0),
        "MEASUREMENT": hdr.get("$MEASUREMENT"), "LUNITS": hdr.get("$LUNITS"),
        "EXTMIN": tuple(hdr.get("$EXTMIN", (0, 0, 0))),
        "EXTMAX": tuple(hdr.get("$EXTMAX", (0, 0, 0))),
        "INSBASE": tuple(hdr.get("$INSBASE", (0, 0, 0))),
        "DIMSCALE": hdr.get("$DIMSCALE"), "LTSCALE": hdr.get("$LTSCALE"),
        "DWGCODEPAGE": hdr.get("$DWGCODEPAGE"),
    }
    layers = []
    for l in doc.layers:
        layers.append({
            "name": l.dxf.name, "color": abs(l.dxf.get("color", 7)),
            "is_off": l.is_off(), "is_frozen": l.is_frozen(), "is_locked": l.is_locked(),
            "linetype": l.dxf.get("linetype", "Continuous"),
            "lineweight": l.dxf.get("lineweight", -3),
            "plot": bool(l.dxf.get("plot", 1)), "handle": l.dxf.handle,
            "true_color": l.dxf.get("true_color"),
        })
    styles = [{"name": s.dxf.name, "font": s.dxf.get("font", ""),
               "bigfont": s.dxf.get("bigfont", ""), "flags": s.dxf.get("flags", 0),
               "height": s.dxf.get("height", 0.0), "handle": s.dxf.handle}
              for s in doc.styles]
    blocks = []
    layout_block_names = {lay.block_record_name.lower() for lay in doc.layouts}
    for b in doc.blocks:
        if b.name.lower() in layout_block_names:
            continue
        brec = b.block_record
        blk = b.block
        counts: dict[str, int] = {}
        n = 0
        for e in b:
            n += 1
            counts[e.dxftype()] = counts.get(e.dxftype(), 0) + 1
        flags = blk.dxf.get("flags", 0) if blk is not None else 0
        blocks.append({
            "name": b.name, "flags": flags,
            "xref_path": blk.dxf.get("xref_path", "") if blk is not None else "",
            "base_point": tuple(blk.dxf.get("base_point", (0, 0, 0))) if blk is not None else None,
            "entity_count": n, "type_counts": counts,
            "handle": blk.dxf.handle if blk is not None else "",
            "is_xref": bool(flags & 4), "is_overlay": bool(flags & 8),
        })
    layouts = []
    entities = []
    texts: dict[str, dict] = {}
    attribs = []
    inserts = []
    for lay in doc.layouts:
        dxfl = lay.dxf_layout
        layouts.append({
            "name": lay.name, "tab_order": dxfl.dxf.get("taborder", 0),
            "handle": dxfl.dxf.handle,
            "device": dxfl.dxf.get("plot_configuration_file", ""),
            "paper": dxfl.dxf.get("paper_size", ""),
            "style_sheet": dxfl.dxf.get("current_style_sheet", ""),
            "paper_w": dxfl.dxf.get("paper_width", 0.0),
            "paper_h": dxfl.dxf.get("paper_height", 0.0),
            "paper_units": dxfl.dxf.get("plot_paper_units", 1),
            "rotation": dxfl.dxf.get("plot_rotation", 0),
            "plot_type": dxfl.dxf.get("plot_type", 5),
            "margins": [dxfl.dxf.get("left_margin", 0.0), dxfl.dxf.get("bottom_margin", 0.0),
                        dxfl.dxf.get("right_margin", 0.0), dxfl.dxf.get("top_margin", 0.0)],
            "is_model": lay.is_modelspace,
        })
        for e in lay:
            t = e.dxftype()
            h = e.dxf.handle
            entities.append({"handle": h, "type": t, "layout": lay.name,
                             "layer": dget(e, "layer", "0")})
            if t in TEXT_TYPES:
                texts[h] = {"type": t, "text": text_of(e) or ""}
            if t == "INSERT":
                inserts.append({
                    "handle": h, "name": e.dxf.name,
                    "insert": tuple(e.dxf.insert),
                    "sx": e.dxf.get("xscale", 1.0), "sy": e.dxf.get("yscale", 1.0),
                    "sz": e.dxf.get("zscale", 1.0),
                    "rotation_deg": e.dxf.get("rotation", 0.0),
                    "normal": tuple(e.dxf.get("extrusion", (0, 0, 1))),
                    "layer": e.dxf.get("layer", "0"), "layout": lay.name,
                })
                for a in e.attribs:
                    attribs.append({"parent": h, "handle": a.dxf.handle,
                                    "tag": a.dxf.tag, "value": a.dxf.text,
                                    "layer": a.dxf.get("layer", "0")})
    return DxfFacts(header, layers, styles, blocks, layouts, entities, texts,
                    attribs, inserts)
