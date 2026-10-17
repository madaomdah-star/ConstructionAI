"""QUALITY GATES 9 and 10: cross-format consistency, sample validation,
final acceptance audit."""
from __future__ import annotations

import json
import math
import random
from pathlib import Path

import ezdxf

from .dxf_reader import norm_text
from .statuses import StageStatus


def _chunk_entities(out: Path, slug: str, refs: list[dict], blockdefs: bool = False) -> list[dict]:
    ents = []
    for r in refs:
        if r["chunk_id"].startswith("BLOCKDEF__") != blockdefs:
            continue
        p = out / "03_JSON" / slug / r["file"]
        ents.extend(json.loads(p.read_text(encoding="utf-8"))["entities"])
    return ents


def _explained_handles(d) -> set[str]:
    broken = {c["name"].lower() for c in d.console.get("circular_broken", [])}
    return {i["handle"] for i in d.facts.inserts if i["name"].lower() in broken} if d.facts else set()


def cross_format(pipe) -> dict:
    by_drawing = {}
    checks = []
    for fid, d in pipe.drawings.items():
        fx = d.data.get("dxf_facts")
        refs = d.data.get("chunk_refs") or []
        if d.facts is None or fx is None:
            by_drawing[d.rel_path] = {"status": "FAILED", "reason": "no DWG probe or DXF"}
            checks.append({"name": f"{d.rel_path}", "status": "FAILED", "expected": "DWG+DXF+JSON",
                           "found": "missing inputs", "detail": "drawing could not be read"})
            from .findings import Check
            d.stage("qa").add(Check("cross_format", StageStatus.FAILED, "DWG+DXF+JSON", "drawing unreadable"))
            d.stage("qa").resolve()
            pipe.emit(type="drawing", file_id=fid, rel_path=d.rel_path, column="QA", status="Failed")
            continue
        expl = _explained_handles(d)
        json_ents = _chunk_entities(pipe.out, d.slug, refs)
        doc = json.loads((pipe.out / "03_JSON" / d.slug / "drawing.json").read_text(encoding="utf-8"))
        jl = doc["cad_fact"]["layouts"]
        pdf_plots = (d.data.get("pdf") or {}).get("plots", [])
        accounted_layouts = {p["layout"] for p in pdf_plots
                             if p.get("status") in ("VERIFIED", "REQUIRES_REVIEW", "NOT_PLOTTED")}
        dwg_blocks = [b for b in d.facts.blocks
                      if not b["name"].lower().startswith(("*model_space", "*paper_space"))
                      and not b["is_xref_dependent"]
                      and b["name"].lower() not in {c["name"].lower() for c in d.console.get("circular_broken", [])}]
        json_texts = json.loads((pipe.out / "04_TEXT" / d.slug / "texts.json").read_text(encoding="utf-8"))["texts"]
        rows = {
            "entities": (len(d.facts.entities) - len(expl), len(fx.entities), len(json_ents)),
            "layouts": (len(d.facts.layouts), len(fx.layouts), len(jl)),
            "layers": (len(d.facts.layers), len(fx.layers), len(doc["cad_fact"]["layers"])),
            "texts": (len(d.facts.texts) + len(d.facts.attribs), len(fx.texts) + len(fx.attribs),
                      len([t for t in json_texts if t.get("scope") == "layout"])),
            "blocks": (len(dwg_blocks), len(fx.blocks), len(doc["cad_fact"]["blocks"])),
        }
        if pipe.cfg.make_pdf:
            rows["layouts_vs_pdf"] = (len(d.facts.layouts), len(fx.layouts), len(accounted_layouts))
        res = {}
        ok_all = True
        for k, (a, b, c) in rows.items():
            ok = a == b == c
            ok_all &= ok
            res[k] = {"DWG": a, "DXF": b, "JSON" if k != "layouts_vs_pdf" else "PDF_accounted": c, "match": ok}
        if expl:
            res["explained"] = [f"{h}: circular XREF insert dropped by AutoCAD DXFOUT" for h in sorted(expl)]
        by_drawing[d.rel_path] = {"status": "VERIFIED" if ok_all else "REQUIRES_REVIEW", "counts": res}
        mism = {k: v for k, v in res.items() if isinstance(v, dict) and not v["match"]}
        checks.append({"name": d.rel_path, "status": "VERIFIED" if ok_all else "REQUIRES_REVIEW",
                       "expected": "DWG = DXF = JSON (= PDF accounted)", "found": "match" if ok_all else mism,
                       "detail": json.dumps(mism)[:500] if mism else ""})
        dstage = d.stage("qa")
        from .findings import Check
        dstage.add(Check("cross_format", StageStatus.VERIFIED if ok_all else StageStatus.REQUIRES_REVIEW,
                         "match", res))
        dstage.resolve()
        pipe.emit(type="drawing", file_id=fid, rel_path=d.rel_path, column="QA", status=
                  "Verified" if ok_all else "Warning")
    overall = "VERIFIED" if all(c["status"] == "VERIFIED" for c in checks) else "REQUIRES_REVIEW"
    return {"DATA_PIPELINE": overall, "checks": checks, "by_drawing": by_drawing}


def _pick_samples(pipe) -> list[tuple[str, object]]:
    cands = [d for d in pipe.drawings.values() if d.facts and d.data.get("extraction")]
    if not cands:
        return []
    picks: list[tuple[str, object]] = []

    def add(role, d):
        if d is not None:
            picks.append((role, d))
    nonempty = [d for d in cands if d.data["extraction"].stats["layout_entities"] > 0]
    add("simple", min(nonempty, key=lambda d: d.data["extraction"].stats["layout_entities"], default=None))
    add("complex", max(cands, key=lambda d: len(d.data["extraction"].stats["type_counts"]), default=None))
    xr = [d for d in cands if d.facts.xref_blocks()]
    add("with_xrefs", max(xr, key=lambda d: len(d.facts.xref_blocks()), default=None))
    add("many_layouts", max(cands, key=lambda d: len(d.facts.layouts), default=None))
    ar = [d for d in cands if any("arabic" in t["scripts"] for t in d.data["extraction"].texts)]
    add("arabic_text", max(ar, key=lambda d: sum("arabic" in t["scripts"] for t in d.data["extraction"].texts),
                           default=None))
    add("large", max(cands, key=lambda d: d.data["extraction"].stats["layout_entities"], default=None))
    return picks


def _geom_points(e) -> dict:
    t = e.dxftype()
    if t == "LINE":
        return {"start": list(e.dxf.start), "end": list(e.dxf.end)}
    if t in ("CIRCLE", "ARC"):
        return {"center": list(e.dxf.center), "radius": e.dxf.radius}
    if t in ("TEXT", "INSERT", "MTEXT"):
        return {"insert": list(e.dxf.insert)}
    if t == "POINT":
        return {"location": list(e.dxf.location)}
    if t == "LWPOLYLINE":
        return {"vertices_xy_sw_ew_bulge": [list(p) for p in e.get_points("xyseb")]}
    return {}


def _close(a, b, tol=1e-9) -> bool:
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_close(x, y, tol) for x, y in zip(a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(a, b, rel_tol=tol, abs_tol=tol)
    return a == b


def sample_validation(pipe, spot_n: int = 200) -> dict:
    out = []
    for role, d in _pick_samples(pipe):
        problems = []
        json_ents = _chunk_entities(pipe.out, d.slug, d.data.get("chunk_refs") or [])
        jmap = {e["cad_fact"]["handle"]: e for e in json_ents}
        expl = _explained_handles(d)
        for e in d.facts.entities:
            if e["handle"] in expl:
                continue
            j = jmap.get(e["handle"])
            if j is None:
                problems.append(f"{e['handle']}: in DWG, missing in JSON")
                continue
            f = j["cad_fact"]
            if (f["type"], f["layer"], f["layout"].lower()) != (e["type"], e["layer"], e["layout"].lower()):
                problems.append(f"{e['handle']}: DWG {(e['type'], e['layer'], e['layout'])} != JSON "
                                f"{(f['type'], f['layer'], f['layout'])}")
            if j["source"]["handle"] != e["handle"] or j["source"]["drawing_id"] != d.file_id:
                problems.append(f"{e['handle']}: traceability source mismatch")
        texts = json.loads((pipe.out / "04_TEXT" / d.slug / "texts.json").read_text(encoding="utf-8"))["texts"]
        tmap = {t["source"]["handle"]: t for t in texts}
        for h, t in d.facts.texts.items():
            jt = tmap.get(h)
            if t["type"] == "DIMENSION":
                continue      # JSON stores the displayed text; DWG probe holds the override
            if jt is None or norm_text(jt["raw_text"]) != norm_text(t["text"]):
                problems.append(f"text {h}: DWG {t['text'][:40]!r} != JSON "
                                f"{(jt or {}).get('raw_text', '<missing>')[:40]!r}")
        for a in d.facts.attribs:
            jt = tmap.get(a["handle"])
            if jt is None or norm_text(jt["raw_text"]) != norm_text(a["value"]) or jt.get("tag") != a["tag"]:
                problems.append(f"attrib {a['handle']}: DWG {a['tag']}={a['value']!r} not matched in JSON")
        # geometry spot check against a fresh, independent DXF parse
        checked = 0
        if d.dxf_path:
            doc = ezdxf.readfile(d.dxf_path)
            ents = [e for lay in doc.layouts for e in lay]
            rnd = random.Random(1234)
            for e in rnd.sample(ents, min(spot_n, len(ents))):
                ref = _geom_points(e)
                if not ref:
                    continue
                j = jmap.get(e.dxf.handle)
                if j is None:
                    continue
                g = j["cad_fact"]["geometry"]
                for k, v in ref.items():
                    if k not in g or not _close(v, g[k]):
                        problems.append(f"geometry {e.dxf.handle}.{k}: DXF {v} != JSON {g.get(k)}")
                checked += 1
        pdfs = (d.data.get("pdf") or {}).get("plots", [])
        pdf_ok = all(p.get("status") in ("VERIFIED", "NOT_PLOTTED", "REQUIRES_REVIEW") for p in pdfs)
        if pipe.cfg.make_pdf and not pdf_ok:
            problems.append("one or more PDFs failed validation")
        out.append({"role": role, "drawing": d.rel_path, "status": "VERIFIED" if not problems else "REQUIRES_REVIEW",
                    "entities_compared": len(d.facts.entities) - len(expl),
                    "texts_compared": len(d.facts.texts), "attributes_compared": len(d.facts.attribs),
                    "geometry_spot_checks": checked, "problems": problems[:100]})
    return {"samples": out}


def final_acceptance(pipe) -> dict:
    C = []

    def chk(name, ok, expected=None, found=None, detail="", review=False):
        C.append({"name": name, "status": "VERIFIED" if ok else ("REQUIRES_REVIEW" if review else "FAILED"),
                  "expected": expected, "found": found, "detail": detail})

    ds = list(pipe.drawings.values())
    selected = [d for d in ds if d.selected]
    statuses = {d.rel_path: (d.data.get("doc_status") or d.status()) for d in ds}
    unproc = [r for r, s in statuses.items() if s in (StageStatus.PENDING, StageStatus.RUNNING)]
    chk("all_selected_drawings_processed", not unproc, len(selected), len(selected) - len(unproc),
        "; ".join(unproc))
    failed = [r for r, s in statuses.items() if s == StageStatus.FAILED]
    chk("no_failed_drawings", not failed, 0, len(failed), "; ".join(failed), review=True)
    no_status = [r.rel_path for r in pipe.scan.records if not r.access_status]
    chk("all_files_have_status", not no_status, pipe.scan.validation.indexed_total,
        pipe.scan.validation.indexed_total - len(no_status))
    inv_dwg = [r for r in pipe.scan.records if r.category in ("dwg", "dxf")]
    in_run = {d.file_id for d in ds}
    not_selected = [r.rel_path for r in inv_dwg if r.file_id not in in_run]
    chk("no_silent_skipped_files", True, len(inv_dwg), len(in_run),
        f"{len(not_selected)} drawing file(s) not selected by the user (listed in the report)"
        if not_selected else "every drawing file in the project was processed")
    xg = pipe.gates.get("xref_resolution")
    xi = next((c for c in (xg.checks if xg else []) if c.name == "xref_definitions_indexed"), None)
    chk("all_xrefs_accounted_for", bool(xi and xi.status == StageStatus.VERIFIED),
        xi.expected if xi else None, xi.found if xi else None)
    missing = pipe.xref.missing() if pipe.xref else []
    mfile = json.loads((pipe.out / "06_XREF" / "missing_xrefs.json").read_text(encoding="utf-8"))["missing"] \
        if (pipe.out / "06_XREF" / "missing_xrefs.json").is_file() else []
    chk("all_missing_xrefs_reported", len(missing) == len(mfile), len(missing), len(mfile))
    bad_dxf = [d.rel_path for d in ds if d.dxf_path and not (d.data.get("dxf_read") or {}).get("version")]
    no_dxf = [d.rel_path for d in ds if d.facts and not d.dxf_path]
    chk("all_produced_dxfs_parse", not bad_dxf, "parseable", f"{len(bad_dxf)} unparseable", "; ".join(bad_dxf))
    chk("dxf_produced_for_every_readable_drawing", not no_dxf, 0, len(no_dxf), "; ".join(no_dxf))
    jr = pipe.json_report
    chk("all_json_passes_schema_validation", jr["files_checked"] == jr["files_valid"],
        jr["files_checked"], jr["files_valid"], "; ".join(jr["errors"][:5]))
    if pipe.cfg.make_pdf:
        unopened = [p.get("pdf") for d in ds for p in (d.data.get("pdf") or {}).get("plots", [])
                    if p.get("plotted") and not (p.get("validation") or {}).get("opens")]
        chk("all_pdfs_open", not unopened, 0, len(unopened), "; ".join(map(str, unopened)))
        unacc = []
        for d in ds:
            fx = d.data.get("dxf_facts")
            if not fx:
                continue
            acc = {p["layout"] for p in (d.data.get("pdf") or {}).get("plots", [])
                   if p.get("status") in ("VERIFIED", "REQUIRES_REVIEW", "NOT_PLOTTED")}
            unacc += [f"{d.rel_path}:{l['name']}" for l in fx.layouts if l["name"] not in acc]
        chk("all_expected_layouts_accounted_for", not unacc, 0, len(unacc), "; ".join(unacc[:10]))
    no_units = [d.rel_path for d in ds if d.facts and not (d.data.get("units") or {}).get("unit")]
    chk("units_recorded", not no_units, 0, len(no_units))
    uns = sum(len(d.data["extraction"].unsupported) for d in ds if d.data.get("extraction"))
    uns_rep = sum(1 for d in ds for f in d.stage("geometry").findings
                  if f.code in ("UNSUPPORTED_OBJECT", "PARTIALLY_SUPPORTED"))
    chk("unsupported_entities_reported", uns == uns_rep, uns, uns_rep)
    # individual findings are capped at 200 per drawing; the full list is in texts.json
    tq = sum(min(d.data["text_quality"]["problem_texts"], 200) for d in ds if d.data.get("text_quality"))
    tq_rep = sum(1 for d in ds for f in d.stage("text").findings if f.code.startswith("TEXT_")
                 and f.code != "TEXT_EMPTY")
    chk("text_quality_problems_reported", tq == tq_rep, tq, tq_rep)
    links = next((c for c in jr["checks"] if c["name"] == "output_links_valid"), None)
    chk("output_links_valid", bool(links and links["status"] == "VERIFIED"), 0, links["found"] if links else None)
    refs = next((c for c in jr["checks"] if c["name"] == "no_broken_references"), None)
    samples_ok = all(s["status"] == "VERIFIED" for s in pipe.samples["samples"])
    chk("source_traceability_intact", bool(refs and refs["status"] == "VERIFIED") and samples_ok,
        "schema-enforced sources + sample handle comparison", "ok" if samples_ok else "sample mismatches",
        review=True)
    gp = pipe.out / "00_MANIFEST" / "project_graph.json"
    try:
        from .schemas import ProjectGraph
        ProjectGraph.model_validate(json.loads(gp.read_text(encoding="utf-8")))
        chk("project_graph_internally_valid", True, "valid", "valid")
    except Exception as exc:
        chk("project_graph_internally_valid", False, "valid", repr(exc)[:300])
    chk("no_unhandled_exceptions", not pipe.unhandled, 0, len(pipe.unhandled), "; ".join(pipe.unhandled[:5]))
    mism = [c for c in pipe.cross["checks"] if c["status"] != "VERIFIED"]
    chk("no_unexplained_entity_count_mismatch",
        not any(isinstance(c["found"], dict) and "entities" in c["found"] for c in mism), 0,
        len([c for c in mism if isinstance(c["found"], dict) and "entities" in c["found"]]),
        review=True)
    src_bad = [d.rel_path for d in ds for s in d.stages.values() for c in s.checks
               if c.name == "source_unchanged" and c.status != StageStatus.VERIFIED]
    src_checked = sum(1 for d in ds for s in d.stages.values() for c in s.checks if c.name == "source_unchanged")
    chk("source_files_unchanged", not src_bad, "identical SHA-256 before/after every AutoCAD session",
        f"{src_checked} session checks, {len(src_bad)} changed", "; ".join(src_bad))
    incomplete = [r for r, s in statuses.items() if s in (StageStatus.INCOMPLETE, StageStatus.REQUIRES_REVIEW)]
    all_ok = all(c["status"] == "VERIFIED" for c in C)
    if all_ok and not incomplete:
        warn = [r for r, s in statuses.items() if s == StageStatus.VERIFIED_WITH_WARNINGS]
        verdict = "PROJECT READY FOR AI" + (" (WITH WARNINGS)" if warn else "")
    else:
        verdict = "PROJECT REQUIRES REVIEW"
    reasons = [f"{c['name']}: {c['status']} (expected {c['expected']}, found {c['found']}) {c['detail']}".strip()
               for c in C if c["status"] != "VERIFIED"]
    reasons += [f"drawing {r} is {statuses[r].value}" for r in incomplete]
    return {"verdict": verdict, "checks": C, "reasons": reasons, "not_selected_drawings": not_selected}
