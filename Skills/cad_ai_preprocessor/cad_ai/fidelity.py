"""QUALITY GATE 4 - DXF output validation and DWG -> DXF fidelity.

Compares what AutoCAD reports about the DWG (probe) with what ezdxf reads
from the exported DXF, handle by handle.  Exact differences are reported;
nothing is summarised away.
"""
from __future__ import annotations

import math

from .acad_session import DwgFacts
from .dxf_reader import DxfFacts, DxfReadResult, norm_text
from .findings import Check, StageResult
from .statuses import Severity, StageStatus

LAYOUT_BLOCK_PREFIXES = ("*model_space", "*paper_space")
EXTENTS_REL_TOL = 1e-6


def _is_layout_block(name: str) -> bool:
    return name.lower().startswith(LAYOUT_BLOCK_PREFIXES)


def _cmp_sets(name: str, dwg: set, dxf: set) -> Check:
    missing = sorted(dwg - dxf)
    extra = sorted(dxf - dwg)
    ok = not missing and not extra
    return Check(name, StageStatus.VERIFIED if ok else StageStatus.REQUIRES_REVIEW,
                 expected=len(dwg), found=len(dxf),
                 detail="" if ok else f"missing_in_dxf={missing[:50]} extra_in_dxf={extra[:50]}"
                 + (f" (+{len(missing) - 50} more)" if len(missing) > 50 else ""))


def _close(a: float, b: float, tol: float) -> bool:
    return math.isclose(a, b, rel_tol=tol, abs_tol=1e-9)


def compare(drawing: str, read: DxfReadResult, dwg: DwgFacts,
            dxf: DxfFacts | None, console: dict | None = None) -> StageResult:
    st = StageResult("dxf_export")
    aff = {"drawing": drawing, "dxf": str(read.path)}
    # XREFs AutoCAD broke as circular at open are dropped by DXFOUT
    # (verified on AutoCAD 2027); their inserts/blocks are explained losses.
    broken = {c["name"].lower() for c in (console or {}).get("circular_broken", [])}
    broken_inserts = {i["handle"] for i in dwg.inserts if i["name"].lower() in broken}

    # 1-4: existence, size, parse, sections
    st.add(Check("dxf_exists", StageStatus.VERIFIED if read.size_bytes > 0 else StageStatus.FAILED,
                 "file exists", read.size_bytes > 0))
    st.add(Check("dxf_size", StageStatus.VERIFIED if read.size_bytes >= 2048 else StageStatus.FAILED,
                 ">= 2048 bytes", read.size_bytes))
    st.add(Check("dxf_ascii", StageStatus.VERIFIED if read.is_ascii else StageStatus.FAILED,
                 "ASCII DXF", "ASCII" if read.is_ascii else "binary/unknown"))
    st.add(Check("dxf_sections",
                 StageStatus.VERIFIED if all(s in read.sections_found for s in
                                             ("HEADER", "TABLES", "BLOCKS", "ENTITIES", "OBJECTS"))
                 else StageStatus.FAILED,
                 ["HEADER", "TABLES", "BLOCKS", "ENTITIES", "OBJECTS"], read.sections_found))
    parse_status = StageStatus.VERIFIED if read.doc is not None and not read.recovered else (
        StageStatus.REQUIRES_REVIEW if read.recovered else StageStatus.FAILED)
    st.add(Check("dxf_parse", parse_status, "strict parse", "recovered" if read.recovered else
                 ("ok" if read.doc is not None else "failed"), read.read_error or ""))
    if read.audit_errors:
        st.finding(severity=Severity.WARNING, code="DXF_AUDIT_ERRORS",
                   message=f"ezdxf audit reported {len(read.audit_errors)} structural problem(s) in the exported DXF.",
                   expected="no audit errors", found="; ".join(read.audit_errors[:10]),
                   why_it_matters="structural DXF problems can make downstream tools misread entities",
                   affected=aff, auto_resolvable=False, requires_review=True,
                   affects_ai_reliability=True)
    if dxf is None:
        st.finding(severity=Severity.CRITICAL, code="DXF_UNREADABLE",
                   message="The exported DXF could not be parsed, so no fidelity comparison was possible.",
                   expected="parseable ASCII DXF", found=read.read_error or "unknown error",
                   why_it_matters="without a valid DXF no AI-ready data can be produced for this drawing",
                   affected=aff, auto_resolvable=False, requires_review=True,
                   affects_ai_reliability=True)
        st.resolve()
        return st

    # 5: units
    dwg_units = int(dwg.header.get("INSUNITS", "-1") or -1)
    dxf_units = int(dxf.header.get("INSUNITS", -2))
    st.add(Check("units_insunits", StageStatus.VERIFIED if dwg_units == dxf_units else StageStatus.FAILED,
                 dwg_units, dxf_units))

    # 6: layers
    st.add(_cmp_sets("layer_names", {l["name"] for l in dwg.layers},
                     {l["name"] for l in dxf.layers}))
    prop_diffs = []
    dxf_layers = {l["name"]: l for l in dxf.layers}
    for l in dwg.layers:
        d = dxf_layers.get(l["name"])
        if d is None:
            continue
        for key in ("color", "is_off", "is_frozen", "is_locked", "linetype"):
            if str(l[key]).lower() != str(d[key]).lower():
                prop_diffs.append(f"{l['name']}.{key}: dwg={l[key]} dxf={d[key]}")
    st.add(Check("layer_properties", StageStatus.VERIFIED if not prop_diffs else StageStatus.REQUIRES_REVIEW,
                 "identical", len(prop_diffs), "; ".join(prop_diffs[:20])))

    # 7-8: entities (handle level) and model space
    dwg_h = {e["handle"]: e for e in dwg.entities if e["handle"] not in broken_inserts}
    dxf_h = {e["handle"]: e for e in dxf.entities}
    if broken_inserts:
        st.metrics["explained_differences"] = [
            f"{h}: INSERT of circular XREF broken by AutoCAD; omitted from DXF" for h in sorted(broken_inserts)]
        st.finding(severity=Severity.WARNING, code="DXF_CIRCULAR_XREF_DROPPED",
                   message=f"AutoCAD broke a circular XREF ({', '.join(sorted(broken))}) when opening "
                           f"{drawing}; the DXF does not contain that attachment.",
                   expected="all XREF attachments present in DXF",
                   found=f"{len(broken_inserts)} XREF insert(s) omitted: {sorted(broken_inserts)}",
                   why_it_matters="tools reading only the DXF will not see this reference; the "
                                  "relationship is preserved in xref_graph.json from the DWG itself",
                   affected=aff | {"handles": sorted(broken_inserts)}, auto_resolvable=False,
                   requires_review=False, affects_ai_reliability=True)
    st.add(_cmp_sets("entity_handles", set(dwg_h), set(dxf_h)))
    type_diffs = [f"{h}: dwg={dwg_h[h]['type']} dxf={dxf_h[h]['type']}"
                  for h in dwg_h.keys() & dxf_h.keys() if dwg_h[h]["type"] != dxf_h[h]["type"]]
    st.add(Check("entity_types", StageStatus.VERIFIED if not type_diffs else StageStatus.REQUIRES_REVIEW,
                 "identical per handle", len(type_diffs), "; ".join(type_diffs[:20])))
    lay_diffs = [f"{h}: dwg={dwg_h[h]['layout']} dxf={dxf_h[h]['layout']}"
                 for h in dwg_h.keys() & dxf_h.keys()
                 if dwg_h[h]["layout"].lower() != dxf_h[h]["layout"].lower()]
    st.add(Check("entity_layout_membership",
                 StageStatus.VERIFIED if not lay_diffs else StageStatus.REQUIRES_REVIEW,
                 "identical per handle", len(lay_diffs), "; ".join(lay_diffs[:20])))
    layer_diffs = [f"{h}: dwg={dwg_h[h]['layer']} dxf={dxf_h[h]['layer']}"
                   for h in dwg_h.keys() & dxf_h.keys() if dwg_h[h]["layer"] != dxf_h[h]["layer"]]
    st.add(Check("entity_layers", StageStatus.VERIFIED if not layer_diffs else StageStatus.REQUIRES_REVIEW,
                 "identical per handle", len(layer_diffs), "; ".join(layer_diffs[:20])))
    dm: dict[str, int] = {}
    for e in dwg_h.values():
        if e["layout"] == "Model":
            dm[e["type"]] = dm.get(e["type"], 0) + 1
    xm = dxf.type_counts("Model")
    st.add(Check("model_space_counts", StageStatus.VERIFIED if dm == xm else StageStatus.REQUIRES_REVIEW,
                 dm, xm))

    # 9: layouts
    st.add(_cmp_sets("layouts", {l["name"] for l in dwg.layouts}, {l["name"] for l in dxf.layouts}))

    # 10: blocks.  Explained difference (verified on AutoCAD 2027): with
    # XREFs loaded, the in-memory DWG holds xref geometry and xref-dependent
    # blocks ("XR|NAME", flag 16), but DXF stores an xref only as an empty
    # block definition + path.  Those are excluded here and recorded; the
    # loaded content counts are cross-checked against the child drawings
    # by the XREF stage.
    explained = list(st.metrics.get("explained_differences", []))
    dwg_b = {}
    for b in dwg.blocks:
        if _is_layout_block(b["name"]):
            continue
        if b["name"].lower() in broken:
            explained.append(f"{b['name']}: circular XREF definition dropped by AutoCAD DXFOUT")
            continue
        if b.get("is_xref_dependent"):
            explained.append(f"{b['name']}: xref-dependent block (not stored in host DXF)")
            continue
        dwg_b[b["name"]] = b
    dxf_b = {b["name"]: b for b in dxf.blocks if not _is_layout_block(b["name"])}
    st.add(_cmp_sets("block_names", set(dwg_b), set(dxf_b)))
    bdiffs = []
    for n in dwg_b.keys() & dxf_b.keys():
        a, b = dwg_b[n]["entity_count"], dxf_b[n]["entity_count"]
        if dwg_b[n]["is_xref"]:
            if b != 0:
                bdiffs.append(f"{n}: xref block unexpectedly has {b} entities in DXF")
            elif a:
                explained.append(f"{n}: loaded xref content ({a} entities) lives in the "
                                 "referenced drawing, not in the host DXF")
            continue
        if a != b:
            bdiffs.append(f"{n}: dwg={a} dxf={b}")
    st.metrics["explained_differences"] = explained
    st.add(Check("block_contents", StageStatus.VERIFIED if not bdiffs else StageStatus.REQUIRES_REVIEW,
                 "identical entity counts", len(bdiffs), "; ".join(bdiffs[:20])))
    xdiffs = [f"{n}: dwg={dwg_b[n]['xref_path']!r} dxf={dxf_b[n]['xref_path']!r}"
              for n in dwg_b.keys() & dxf_b.keys()
              if dwg_b[n]["is_xref"] and dwg_b[n]["xref_path"] != dxf_b[n]["xref_path"]]
    st.add(Check("xref_paths", StageStatus.VERIFIED if not xdiffs else StageStatus.REQUIRES_REVIEW,
                 "identical", len(xdiffs), "; ".join(xdiffs)))

    # 11: text (exact value per handle) and attributes
    tdiffs = []
    for h, t in dwg.texts.items():
        d = dxf.texts.get(h)
        if d is None:
            tdiffs.append(f"{h}: missing in DXF")
        elif norm_text(t["text"]) != norm_text(d["text"]):
            tdiffs.append(f"{h}: dwg={t['text'][:60]!r} dxf={d['text'][:60]!r}")
    st.add(Check("text_values", StageStatus.VERIFIED if not tdiffs else StageStatus.REQUIRES_REVIEW,
                 len(dwg.texts), len(dwg.texts) - len(tdiffs), "; ".join(tdiffs[:20])))
    da = {a["handle"]: a for a in dwg.attribs}
    xa = {a["handle"]: a for a in dxf.attribs}
    adiffs = [f"{h}: missing" for h in da.keys() - xa.keys()]
    adiffs += [f"{h}: dwg={da[h]['value']!r} dxf={xa[h]['value']!r}"
               for h in da.keys() & xa.keys()
               if norm_text(da[h]["value"]) != norm_text(xa[h]["value"]) or da[h]["tag"] != xa[h]["tag"]]
    st.add(Check("attribute_values", StageStatus.VERIFIED if not adiffs else StageStatus.REQUIRES_REVIEW,
                 len(da), len(da) - len(adiffs), "; ".join(adiffs[:20])))

    # 12: extents
    def _p(s):
        try:
            return tuple(float(v) for v in str(s).split(","))
        except ValueError:
            return None
    emin, emax = _p(dwg.header.get("EXTMIN", "")), _p(dwg.header.get("EXTMAX", ""))
    xmin, xmax = dxf.header["EXTMIN"], dxf.header["EXTMAX"]
    ext_ok = emin is not None and emax is not None and all(
        _close(a, b, EXTENTS_REL_TOL) for a, b in zip(emin + emax, tuple(xmin) + tuple(xmax)))
    st.add(Check("extents", StageStatus.VERIFIED if ext_ok else StageStatus.REQUIRES_REVIEW,
                 {"min": emin, "max": emax}, {"min": list(xmin), "max": list(xmax)}))

    failed = [c for c in st.checks if c.status not in (StageStatus.VERIFIED,)]
    for c in failed:
        st.finding(severity=Severity.ERROR if c.status == StageStatus.FAILED else Severity.WARNING,
                   code=f"DXF_FIDELITY_{c.name.upper()}",
                   message=f"DWG and DXF disagree on '{c.name}'.",
                   expected=str(c.expected)[:500], found=f"{str(c.found)[:300]} {c.detail[:700]}",
                   why_it_matters="the DXF is the basis of all AI outputs; any unexplained "
                                  "difference means information may be lost or altered",
                   affected=aff, auto_resolvable=False, requires_review=True,
                   affects_ai_reliability=True)
    st.metrics |= {
        "dwg_entities": len(dwg.entities), "dxf_entities": len(dxf.entities),
        "dwg_layers": len(dwg.layers), "dxf_layers": len(dxf.layers),
        "dwg_layouts": len(dwg.layouts), "dxf_layouts": len(dxf.layouts),
        "dwg_texts": len(dwg.texts), "dxf_texts": len(dxf.texts),
        "dwg_blocks": len(dwg_b), "dxf_blocks": len(dxf_b),
    }
    st.resolve()
    return st
