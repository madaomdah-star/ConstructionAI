"""Manifest, AI_READINESS.json, project_summary.md, processing_report.html."""
from __future__ import annotations

import html
import json
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from .outputs import write_json
from .statuses import Severity, StageStatus

COLS = [("DWG", "dwg_probe"), ("XREF", "xref"), ("DXF", "dxf_export"), ("PDF", "pdf"),
        ("JSON", "json"), ("Geometry", "geometry"), ("Text", "text"), ("QA", "qa")]


def _ratio(a, b):
    return round(a / b, 6) if b else None


def drawing_rows(pipe) -> list[dict]:
    rows = []
    for d in pipe.drawings.values():
        st = d.data.get("doc_status") or d.status()
        fs = [f for s in d.stages.values() for f in s.findings]
        row = {"file_id": d.file_id, "drawing": d.rel_path, "slug": d.slug,
               "overall": st.value if isinstance(st, StageStatus) else st,
               "errors": sum(f.severity in (Severity.ERROR, Severity.CRITICAL) for f in fs),
               "warnings": sum(f.severity == Severity.WARNING for f in fs),
               "missing_xrefs": sum(1 for x in (pipe.xref.definitions if pipe.xref else [])
                                    if x["host_file_id"] == d.file_id and x["status"] in ("MISSING", "AMBIGUOUS")),
               "dependency_only": d.added_as_dependency,
               "units": (d.data.get("units") or {}).get("unit"),
               "messages": d.user_errors}
        for col, key in COLS:
            row[col] = d.stages[key].status.value if key in d.stages else "PENDING"
        rows.append(row)
    return rows


def readiness(pipe) -> dict:
    ds = list(pipe.drawings.values())
    v = pipe.scan.validation
    xdefs = pipe.xref.definitions if pipe.xref else []
    ok_x = sum(1 for x in xdefs if x["status"] in ("RESOLVED", "UNLOADED"))
    recs = [r for d in ds if d.data.get("extraction") for r in d.data["extraction"].records +
            d.data["extraction"].block_records]
    ok_geo = sum(1 for r in recs if r["support"] == "SUPPORTED" and "GEOMETRY_EXTRACTION_ERROR" not in r["flags"])
    texts = [t for d in ds if d.data.get("extraction") for t in d.data["extraction"].texts]
    bad_t = sum(1 for t in texts if t["issues"] and not all(i["code"] == "EMPTY_TEXT" for i in t["issues"]))
    plots = [p for d in ds for p in (d.data.get("pdf") or {}).get("plots", []) if p["plan"]["plot"]]
    ok_pdf = sum(1 for p in plots if p.get("status") == "VERIFIED")
    jr = pipe.json_report
    with_dxf = [d for d in ds if d.dxf_path]
    ok_fid = sum(1 for d in with_dxf if d.stage("dxf_export").status.is_terminal_ok)
    src = [c for d in ds for s in d.stages.values() for c in s.checks if c.name == "source_unchanged"]
    samples = pipe.samples["samples"]
    readable = [d for d in ds if d.facts]
    r = {
        "project_discovery": _ratio(v.indexed_total, v.discovered_total),
        "drawings_readable": _ratio(len(readable), len(ds)),
        "xref_integrity": _ratio(ok_x, len(xdefs)),
        "dxf_fidelity": _ratio(ok_fid, len(with_dxf)),
        "geometry": _ratio(ok_geo, len(recs)),
        "text": _ratio(len(texts) - bad_t, len(texts)),
        "pdf": _ratio(ok_pdf, len(plots)) if pipe.cfg.make_pdf else None,
        "json": _ratio(jr["files_valid"], jr["files_checked"]),
        "traceability": _ratio(sum(s["status"] == "VERIFIED" for s in samples), len(samples)),
        "source_protection": _ratio(sum(c.status == StageStatus.VERIFIED for c in src), len(src)),
    }
    definitions = {
        "project_discovery": "files indexed / files discovered on disk",
        "drawings_readable": "drawings AutoCAD could open and probe / drawings processed",
        "xref_integrity": "XREF definitions resolved to an existing file (loaded or unloaded) / all XREF definitions",
        "dxf_fidelity": "DXFs whose DWG<->DXF handle-level comparison passed (incl. explained differences) / DXFs",
        "geometry": "entity records fully interpreted without extraction error / all entity records",
        "text": "texts without encoding/garbling problems / all texts",
        "pdf": "plotted PDFs that passed validation without suspicion / planned plots",
        "json": "JSON files that parse and pass schema validation / JSON files",
        "traceability": "sample drawings whose every handle/text/attribute matched DWG<->JSON / samples",
        "source_protection": "AutoCAD sessions after which the source SHA-256 was unchanged / sessions",
    }
    blocking, warnings = [], []
    for d in ds:
        st = d.data.get("doc_status") or d.status()
        if st in (StageStatus.FAILED, StageStatus.INCOMPLETE):
            reason = "; ".join(d.user_errors) or "; ".join(
                f.message for s in d.stages.values() for f in s.findings
                if f.severity in (Severity.ERROR, Severity.CRITICAL))[:600]
            blocking.append({"drawing": d.rel_path, "status": st.value, "reason": reason})
    cnt = Counter()
    for d in ds:
        for s in d.stages.values():
            for f in s.findings:
                if f.severity == Severity.WARNING:
                    cnt[f.code] += 1
    for f in pipe.gates.get("xref_resolution").findings if pipe.gates.get("xref_resolution") else []:
        if f.severity == Severity.WARNING:
            cnt[f.code] += 1
    names = {"FONT_MISSING": "text style(s) with missing fonts", "XREF_UNLOADED": "unloaded external reference(s)",
             "GEOMETRY_ZERO_LENGTH": "drawing(s) with zero-length geometry",
             "GEOMETRY_DISTANT_ENTITY": "drawing(s) with entities far from the main area",
             "GEOMETRY_SELF_INTERSECTION": "drawing(s) with self-intersecting outlines",
             "CONTENT_TOO_SMALL_ON_SHEET": "model plot(s) where content is tiny on the sheet",
             "DXF_CIRCULAR_XREF_DROPPED": "DXF(s) missing a circular XREF attachment",
             "UNSUPPORTED_OBJECT": "unsupported/custom object(s)"}
    for code, n in cnt.most_common():
        warnings.append(f"{n} {names.get(code, code)}")
    overall = StageStatus.VERIFIED
    gate_states = [g.status for g in pipe.gates.values()]
    from .statuses import worst
    overall = worst(gate_states) if gate_states else StageStatus.FAILED
    if pipe.acceptance["verdict"].startswith("PROJECT READY") and overall == StageStatus.VERIFIED and warnings:
        overall = StageStatus.VERIFIED_WITH_WARNINGS
    return {"overall_status": overall.value, "verdict": pipe.acceptance["verdict"], "readiness": r,
            "readiness_definitions": definitions, "blocking_issues": blocking, "warnings": warnings,
            "note": "every readiness value is a measured ratio (see readiness_definitions); null = not applicable"}


def _pipeline_version() -> str:
    from .pipeline import PIPELINE_VERSION
    return PIPELINE_VERSION


def write_reports(pipe) -> dict:
    m = pipe.dirs["00_MANIFEST"]
    rows = drawing_rows(pipe)
    ready = readiness(pipe)
    write_json(m / "AI_READINESS.json", ready)
    gates = {k: g.to_dict() for k, g in pipe.gates.items()}
    write_json(m / "project_manifest.json", {
        "schema_version": "1.0", "kind": "project_manifest", "project_id": pipe.project_id,
        "project_root": str(pipe.root), "output_dir": str(pipe.out),
        "generated_utc": datetime.now(timezone.utc).isoformat(), "pipeline_version": _pipeline_version(),
        "verdict": pipe.acceptance["verdict"], "quality_gates": {k: g["status"] for k, g in gates.items()},
        "inventory": [r.to_dict() for r in pipe.scan.records],
        "duplicates": pipe.scan.duplicates.to_dict(), "scan_validation": pipe.scan.validation.to_dict(),
        "drawings": rows, "not_selected_drawings": pipe.acceptance.get("not_selected_drawings", []),
        "output_structure": {k: str(v.relative_to(pipe.out)) for k, v in pipe.dirs.items()},
    })
    write_json(m / "quality_gates.json", gates)
    write_json(m / "final_acceptance.json", pipe.acceptance)
    # project-level chunk index for AI navigation
    idx = []
    for d in pipe.drawings.values():
        dp = pipe.out / "03_JSON" / d.slug / "drawing.json"
        if not dp.is_file():
            continue
        doc = json.loads(dp.read_text(encoding="utf-8"))
        disc = (doc["ai_inference"].get("classification") or {}).get("disciplines") or []
        tb = (doc["ai_inference"].get("title_block") or {}).get("fields", {})
        idx.append({"drawing_id": d.file_id, "drawing": d.rel_path, "status": doc["status"],
                    "drawing_json": f"03_JSON/{d.slug}/drawing.json", "texts": doc["outputs"].get("texts"),
                    "units": doc["units"]["unit"], "discipline_inference": disc[:3],
                    "drawing_number": (tb.get("drawing_number") or {}).get("value"),
                    "title": (tb.get("drawing_title") or {}).get("value"),
                    "chunks": [{k: c[k] for k in ("chunk_id", "file", "layout", "layer", "entity_count",
                                                   "type_counts", "bbox")} for c in doc["chunks"]]})
    write_json(pipe.out / "03_JSON" / "index.json", {"schema_version": "1.0", "kind": "project_index",
                                                     "how_to_use": "pick drawings by discipline/number, then "
                                                     "chunks by layout/layer/bbox; every entity carries a source "
                                                     "(drawing_id, handle, layer, layout)", "drawings": idx})
    (m / "project_summary.md").write_text(summary_md(pipe, rows, ready), encoding="utf-8")
    (m / "processing_report.html").write_text(report_html(pipe, rows, ready, gates), encoding="utf-8")
    write_json(m / "drawing_review.json", rows)
    dash = dashboard(pipe, rows, ready)
    write_json(m / "dashboard.json", dash)
    return {"verdict": pipe.acceptance["verdict"], "overall_status": ready["overall_status"],
            "dashboard": dash, "report": str(m / "processing_report.html"), "output": str(pipe.out),
            "rows": rows}


def dashboard(pipe, rows, ready) -> dict:
    st = Counter(r["overall"] for r in rows)
    unread = sum(d.data["text_quality"]["problem_texts"] for d in pipe.drawings.values() if d.data.get("text_quality"))
    unit_conf = sum(1 for d in pipe.drawings.values() if (d.data.get("units") or {}).get("conflicts"))
    unsup = sum(len(d.data["extraction"].unsupported) for d in pipe.drawings.values() if d.data.get("extraction"))
    return {"total_drawings": len(rows), "verified": st.get("VERIFIED", 0),
            "warnings": st.get("VERIFIED_WITH_WARNINGS", 0) + st.get("REQUIRES_REVIEW", 0),
            "incomplete": st.get("INCOMPLETE", 0), "failed": st.get("FAILED", 0),
            "missing_xrefs": len(pipe.xref.missing()) if pipe.xref else 0,
            "unsupported_entities": unsup, "unreadable_texts": unread, "unit_conflicts": unit_conf,
            "revision_conflicts": pipe.revisions["contradiction_count"] if hasattr(pipe, "revisions") else 0,
            "verdict": pipe.acceptance["verdict"]}


def summary_md(pipe, rows, ready) -> str:
    L = [f"# Project summary — {pipe.root.name}", "",
         f"**Verdict: {pipe.acceptance['verdict']}**  ", f"Overall status: `{ready['overall_status']}`  ",
         f"Generated: {datetime.now(timezone.utc).isoformat()}  ", f"Source: `{pipe.root}` (read-only)  ",
         f"Output: `{pipe.out}`", "", "## Overview", ""]
    v = pipe.scan.validation
    L += [f"- Files discovered/indexed: {v.discovered_total}/{v.indexed_total}",
          f"- Drawings processed: {len(rows)} ({sum(r['dependency_only'] for r in rows)} added as XREF dependencies)",
          f"- File types: " + ", ".join(f"{k}={d['indexed']}" for k, d in sorted(v.by_category.items())), ""]
    L += ["## Quality gates", "", "| Gate | Status |", "|---|---|"]
    L += [f"| {k} | {g.status.value} |" for k, g in pipe.gates.items()]
    disc = Counter()
    for d in pipe.drawings.values():
        dd = ((d.data.get("inference") or {}).get("disciplines") or [])
        if dd:
            disc[dd[0]["category"]] += 1
    L += ["", "## Disciplines (AI inference — not fact)", ""]
    L += [f"- {c}: {n} drawing(s)" for c, n in disc.most_common()] or ["- none inferred"]
    L += ["", "## Drawing list", "", "| Drawing | Status | Units | No. | Title | Rev |", "|---|---|---|---|---|---|"]
    for d in sorted(pipe.drawings.values(), key=lambda d: d.rel_path):
        tb = (d.data.get("title_block") or {}).get("fields", {})
        st = d.data.get("doc_status") or d.status()
        L.append(f"| {d.rel_path} | {st.value} | {(d.data.get('units') or {}).get('unit', '-')} | "
                 f"{(tb.get('drawing_number') or {}).get('value') or '-'} | "
                 f"{(tb.get('drawing_title') or {}).get('value') or '-'} | {(tb.get('revision') or {}).get('value') or '-'} |")
    main = sorted([d for d in pipe.drawings.values() if d.data.get("extraction")],
                  key=lambda d: -d.data["extraction"].stats["layout_entities"])[:5]
    L += ["", "## Main drawings (by content size)", ""] + [
        f"- {d.rel_path}: {d.data['extraction'].stats['layout_entities']} entities, "
        f"{d.data['extraction'].stats['texts']} texts" for d in main]
    L += ["", "## XREF relationships", "", "```", (pipe.xref.tree_text if pipe.xref else "") or "(none)", "```"]
    miss = pipe.xref.missing() if pipe.xref else []
    L += ["", "## Missing references", ""] + ([f"- `{m['xref_name']}` in {m['host_drawing']} (stored path "
                                              f"`{m['stored_path']}`): {m['status']}" for m in miss] or ["- none"])
    L += ["", "## Revisions", ""]
    for g in pipe.revisions["groups"]:
        L.append(f"- **{g['group']}**: " + ", ".join(f"{m['rel_path']} (file rev {m['filename_revision']}, "
                                                      f"title block rev {m['titleblock_revision']})" for m in g["members"]))
        L.append(f"  - latest: {g['latest'] or 'NOT DETERMINED'} — {g['latest_reason']}")
        L += [f"  - ⚠ {c}" for c in g["contradictions"]]
    if not pipe.revisions["groups"]:
        L.append("- no revision series detected")
    L += ["", "## Units", ""]
    for d in sorted(pipe.drawings.values(), key=lambda d: d.rel_path):
        u = d.data.get("units")
        if u:
            L.append(f"- {d.rel_path}: **{u['unit']}** (confidence {u['confidence']}; evidence: "
                     f"{'; '.join(u['evidence']) or 'none'}" + (f"; CONFLICTS: {'; '.join(u['conflicts'])}" if u['conflicts'] else "") + ")")
    L += ["", "## Processing warnings", ""] + ([f"- {w}" for w in ready["warnings"]] or ["- none"])
    L += ["", "## Important uncertainties / blocking issues", ""] + (
        [f"- **{b['drawing']}** ({b['status']}): {b['reason']}" for b in ready["blocking_issues"]] or ["- none"])
    L += [f"- {r}" for r in pipe.acceptance["reasons"][:30]]
    L += ["", "## Output structure", "", "```",
          "00_MANIFEST  project_manifest.json, project_graph.json, project_summary.md, processing_report.html, AI_READINESS.json",
          "01_DXF       AutoCAD-exported ASCII DXF (R2018), one per drawing",
          "02_PDF       AutoCAD-plotted PDFs per layout (+ plot plans in drawing.json)",
          "03_JSON      index.json + <drawing>/drawing.json + chunks/*.json (CAD_FACT / DERIVED_GEOMETRY / AI_INFERENCE)",
          "04_TEXT      texts.json (raw + clean), texts.md, text_quality.json",
          "05_GEOMETRY  quantities.json, sanity.json",
          "06_XREF      xref_graph.json, xref_instances.json, missing_xrefs.json, xref_tree.txt",
          "07_SPATIAL_INDEX  R-tree index per drawing + entity map",
          "08_QA        per-drawing stage reports, fidelity, cross_format.json, sample_validation.json",
          "09_PREVIEWS  PNG previews per layout", "10_LOGS      pipeline.log, AutoCAD console logs, processing.db", "```"]
    return "\n".join(L) + "\n"


CSS = """
:root{--bg:#f7f7f5;--fg:#1d1d1b;--muted:#6b6b66;--card:#fff;--line:#e4e3de;--ok:#1f7a3f;--warn:#9a6700;--bad:#b42318;--info:#2f5d8a}
@media (prefers-color-scheme:dark){:root{--bg:#161615;--fg:#ecebe6;--muted:#a3a29b;--card:#1f1f1d;--line:#34332f;--ok:#5cc184;--warn:#e3b341;--bad:#ff7b72;--info:#79b8ff}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,Segoe UI,sans-serif}
main{max-width:1200px;margin:0 auto;padding:24px 16px}h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:28px 0 8px}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:14px 16px;margin:8px 0}
.verdict{font-size:18px;font-weight:600}.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px}
.tile{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px}.tile b{display:block;font-size:20px}
.tile span{color:var(--muted);font-size:12px}table{border-collapse:collapse;width:100%;font-size:13px}
th,td{border-bottom:1px solid var(--line);padding:5px 6px;text-align:left;vertical-align:top}th{cursor:pointer;color:var(--muted);font-weight:600;white-space:nowrap}
.s{font-weight:600;white-space:nowrap}.VERIFIED{color:var(--ok)}.VERIFIED_WITH_WARNINGS,.REQUIRES_REVIEW{color:var(--warn)}
.INCOMPLETE,.FAILED{color:var(--bad)}.PENDING{color:var(--muted)}pre{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px;overflow:auto}
.wrap{overflow-x:auto}details{margin:4px 0}small{color:var(--muted)}
"""
JS = """
document.querySelectorAll('table.sortable th').forEach((th,i)=>th.addEventListener('click',()=>{
 const t=th.closest('table'),b=t.tBodies[0],r=[...b.rows],asc=th.dataset.asc!=='1';th.dataset.asc=asc?'1':'0';
 r.sort((a,c)=>{const x=a.cells[i].dataset.v??a.cells[i].innerText,y=c.cells[i].dataset.v??c.cells[i].innerText;
 const nx=parseFloat(x),ny=parseFloat(y);return (isNaN(nx)||isNaN(ny)?x.localeCompare(y):nx-ny)*(asc?1:-1)});
 r.forEach(x=>b.appendChild(x))}));
"""
RANK = {"VERIFIED": 0, "VERIFIED_WITH_WARNINGS": 1, "REQUIRES_REVIEW": 2, "INCOMPLETE": 3, "FAILED": 4, "PENDING": 5}


def _s(v) -> str:
    v = str(v)
    return f'<td class="s {html.escape(v)}" data-v="{RANK.get(v, 9)}">{html.escape(v)}</td>'


def report_html(pipe, rows, ready, gates) -> str:
    e = html.escape
    dash = dashboard(pipe, rows, ready)
    env = pipe.env.to_dict() if pipe.env else {}
    P = [f"<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
         f"<title>CAD AI Processing Report</title><style>{CSS}</style></head><body><main>",
         f"<h1>CAD AI Preprocessor — processing report</h1><small>{e(str(pipe.root))} → {e(str(pipe.out))} · "
         f"{datetime.now(timezone.utc).isoformat()} · {time.time() - pipe.started:.0f}s</small>",
         f"<div class='card verdict {'VERIFIED' if dash['verdict'].startswith('PROJECT READY') else 'REQUIRES_REVIEW'}'>"
         f"{e(dash['verdict'])}</div><div class=tiles>"]
    for k, lab in [("total_drawings", "Total drawings"), ("verified", "Verified"), ("warnings", "Warnings / review"),
                   ("incomplete", "Incomplete"), ("failed", "Failed"), ("missing_xrefs", "Missing XREFs"),
                   ("unsupported_entities", "Unsupported entities"), ("unreadable_texts", "Unreadable texts"),
                   ("unit_conflicts", "Unit conflicts"), ("revision_conflicts", "Revision conflicts")]:
        P.append(f"<div class=tile><b>{dash[k]}</b><span>{lab}</span></div>")
    P.append("</div>")
    if pipe.acceptance["reasons"]:
        P.append("<h2>Why review is required</h2><div class=card><ul>" + "".join(
            f"<li>{e(r)}</li>" for r in pipe.acceptance["reasons"]) + "</ul></div>")
    P.append("<h2>Quality gates</h2><div class=wrap><table><tr><th>Gate</th><th>Status</th><th>Checks</th><th>Findings</th></tr>")
    for k, g in gates.items():
        P.append(f"<tr><td>{e(k)}</td>{_s(g['status'])}<td>{len(g['checks'])}</td><td>{len(g['findings'])}</td></tr>")
    P.append("</table></div><h2>AI readiness (measured ratios)</h2><div class=wrap><table><tr><th>Metric</th><th>Value</th><th>Definition</th></tr>")
    for k, v in ready["readiness"].items():
        P.append(f"<tr><td>{e(k)}</td><td>{'n/a' if v is None else f'{v:.4f}'}</td><td>{e(ready['readiness_definitions'][k])}</td></tr>")
    P.append("</table></div><h2>Final acceptance test</h2><div class=wrap><table><tr><th>Check</th><th>Status</th><th>Expected</th><th>Found</th><th>Detail</th></tr>")
    for c in pipe.acceptance["checks"]:
        P.append(f"<tr><td>{e(c['name'])}</td>{_s(c['status'])}<td>{e(str(c['expected']))}</td><td>{e(str(c['found']))}</td><td>{e(str(c['detail']))}</td></tr>")
    P.append("</table></div><h2>Drawing review</h2><small>click a column header to sort</small><div class=wrap><table class=sortable><thead><tr>"
             "<th>Drawing</th>" + "".join(f"<th>{c}</th>" for c, _ in COLS) +
             "<th>Overall</th><th>Errors</th><th>Warnings</th><th>Missing XREF</th><th>Units</th></tr></thead><tbody>")
    for r in rows:
        P.append(f"<tr><td>{e(r['drawing'])}{' <small>(XREF dependency)</small>' if r['dependency_only'] else ''}</td>"
                 + "".join(_s(r[c]) for c, _ in COLS) + _s(r["overall"]) +
                 f"<td>{r['errors']}</td><td>{r['warnings']}</td><td>{r['missing_xrefs']}</td><td>{e(str(r['units']))}</td></tr>")
    P.append("</tbody></table></div>")
    P.append("<h2>System environment</h2><div class=wrap><table><tr><th>Check</th><th>Status</th><th>Detail</th></tr>")
    for c in env.get("checks", []):
        P.append(f"<tr><td>{e(c['name'])}</td>{_s(c['status'])}<td>{e(c['detail'])}</td></tr>")
    P.append("</table></div>")
    v = pipe.scan.validation
    P.append(f"<h2>File inventory</h2><div class=card>Discovered {v.discovered_total}, indexed {v.indexed_total}, "
             f"difference {v.discovered_total - v.indexed_total} ({e(v.detail)})</div><div class=wrap><table><tr><th>Category</th><th>Discovered</th><th>Indexed</th><th>Diff</th></tr>")
    for k, d in sorted(v.by_category.items()):
        P.append(f"<tr><td>{e(k)}</td><td>{d['discovered']}</td><td>{d['indexed']}</td><td>{d['difference']}</td></tr>")
    P.append("</table></div>")
    du = pipe.scan.duplicates
    if du.duplicate_files or du.same_name_diff_content:
        P.append("<div class=card><b>Duplicates</b><ul>" + "".join(
            f"<li>identical content: {e(', '.join(g))}</li>" for g in du.duplicate_files) + "".join(
            f"<li>same name, different content: {e(', '.join(g))}</li>" for g in du.same_name_diff_content) + "</ul></div>")
    P.append("<h2>XREF graph</h2><pre>" + e((pipe.xref.tree_text if pipe.xref else "") or "(none)") + "</pre>")
    miss = pipe.xref.missing() if pipe.xref else []
    P.append("<h2>Missing XREFs</h2><div class=wrap><table><tr><th>Host</th><th>XREF</th><th>Stored path</th><th>Status</th><th>Candidates</th></tr>")
    P += [f"<tr><td>{e(m['host_drawing'])}</td><td>{e(m['xref_name'])}</td><td>{e(m['stored_path'])}</td>{_s('INCOMPLETE')}"
          f"<td>{e('; '.join(m['candidates']))}</td></tr>" for m in miss] or ["<tr><td colspan=5>none</td></tr>"]
    P.append("</table></div><h2>Entity fidelity · cross-format consistency</h2><div class=wrap><table><tr><th>Drawing</th><th>Status</th><th>Entities DWG/DXF/JSON</th><th>Layouts DWG/DXF/JSON</th><th>Layers</th><th>Texts</th><th>Blocks</th><th>Layouts accounted in PDF</th></tr>")
    for name, c in pipe.cross.get("by_drawing", {}).items():
        cc = c.get("counts", {})
        f = lambda k: "/".join(str(x) for k2, x in cc.get(k, {}).items() if k2 != "match") if k in cc else "-"
        P.append(f"<tr><td>{e(name)}</td>{_s(c['status'])}<td>{f('entities')}</td><td>{f('layouts')}</td><td>{f('layers')}</td>"
                 f"<td>{f('texts')}</td><td>{f('blocks')}</td><td>{f('layouts_vs_pdf')}</td></tr>")
    P.append("</table></div><h2>Sample validation</h2><div class=wrap><table><tr><th>Role</th><th>Drawing</th><th>Status</th><th>Entities</th><th>Texts</th><th>Attribs</th><th>Geometry checks</th><th>Problems</th></tr>")
    for s in pipe.samples["samples"]:
        P.append(f"<tr><td>{e(s['role'])}</td><td>{e(s['drawing'])}</td>{_s(s['status'])}<td>{s['entities_compared']}</td>"
                 f"<td>{s['texts_compared']}</td><td>{s['attributes_compared']}</td><td>{s['geometry_spot_checks']}</td>"
                 f"<td>{e('; '.join(s['problems'][:5]))}</td></tr>")
    P.append("</table></div><h2>Text quality · units · PDF</h2><div class=wrap><table><tr><th>Drawing</th><th>Text score</th><th>Problem texts</th><th>Missing fonts</th><th>Units</th><th>Conf.</th><th>PDFs</th></tr>")
    for d in sorted(pipe.drawings.values(), key=lambda d: d.rel_path):
        tq = d.data.get("text_quality") or {}
        u = d.data.get("units") or {}
        plots = (d.data.get("pdf") or {}).get("plots", [])
        pdf_txt = ", ".join(f"{p['layout']}={p.get('status')}" for p in plots) or "-"
        P.append(f"<tr><td>{e(d.rel_path)}</td><td>{tq.get('text_quality_score', '-')}</td><td>{tq.get('problem_texts', '-')}</td>"
                 f"<td>{e(', '.join(f'{k}: {v}' for k, v in (tq.get('missing_fonts') or {}).items()) or '-')}</td>"
                 f"<td>{e(str(u.get('unit', '-')))}</td><td>{u.get('confidence', '-')}</td>"
                 f"<td>{e(pdf_txt)}</td></tr>")
    P.append("</table></div><h2>Unsupported objects</h2><div class=wrap><table><tr><th>Drawing</th><th>Class</th><th>Handle</th><th>Layer</th><th>Reason</th></tr>")
    uns = [(d.rel_path, u) for d in pipe.drawings.values() if d.data.get("extraction") for u in d.data["extraction"].unsupported]
    P += [f"<tr><td>{e(r)}</td><td>{e(u['object_class'])}</td><td>{e(u['handle'])}</td><td>{e(str(u['layer']))}</td><td>{e(u['reason'])}</td></tr>"
          for r, u in uns] or ["<tr><td colspan=5>none</td></tr>"]
    P.append("</table></div><h2>JSON validation</h2>")
    jr = pipe.json_report
    P.append(f"<div class=card>{jr['files_valid']} / {jr['files_checked']} JSON files valid</div><div class=wrap><table><tr><th>Check</th><th>Status</th><th>Found</th></tr>")
    P += [f"<tr><td>{e(c['name'])}</td>{_s(c['status'])}<td>{e(str(c['found']))}</td></tr>" for c in jr["checks"]]
    P.append("</table></div><h2>Errors and warnings</h2>")
    allf = [(d.rel_path, f) for d in pipe.drawings.values() for s in d.stages.values() for f in s.findings]
    allf += [("(project)", f) for g in pipe.gates.values() for f in g.findings if not f.affected.get("drawing")]
    sev = {"CRITICAL": 0, "ERROR": 1, "WARNING": 2, "INFO": 3}
    for r, f in sorted(allf, key=lambda x: sev[x[1].severity.value]):
        P.append(f"<details><summary><span class='s {'FAILED' if f.severity.value in ('ERROR', 'CRITICAL') else 'REQUIRES_REVIEW' if f.severity.value == 'WARNING' else 'PENDING'}'>"
                 f"{f.severity.value}</span> {e(f.code)} — {e(f.message)}</summary><div class=card>"
                 f"<b>Expected:</b> {e(f.expected)}<br><b>Found:</b> {e(f.found)}<br><b>Why it matters:</b> {e(f.why_it_matters)}<br>"
                 f"<b>Affected:</b> {e(json.dumps(f.affected, ensure_ascii=False, default=str))}<br>"
                 f"<b>Auto-resolvable:</b> {f.auto_resolvable} · <b>Requires review:</b> {f.requires_review} · "
                 f"<b>Affects AI reliability:</b> {f.affects_ai_reliability}</div></details>")
    P.append(f"<script>{JS}</script></main></body></html>")
    return "\n".join(P)
