"""Exercise the adopted stack: probe corpus DWGs + run XREF analysis."""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cad_ai.acad_session import DwgFacts, probe_and_export  # noqa: E402
from cad_ai.env_check import discover_acad_installations  # noqa: E402
from cad_ai.xref import DrawingNode, analyze  # noqa: E402
from cad_ai.scanner import file_id_for  # noqa: E402

installs = discover_acad_installations()
cc = next(a for a in installs if a.year >= "2027").coreconsole_exe

corpus = ROOT / "tests" / "fixtures" / "project"
dwg_dir = corpus
out = corpus / "AI_PROJECT" / "06_XREF"
work = out / "work"
shutil.rmtree(work, ignore_errors=True)
out.mkdir(parents=True, exist_ok=True)

dwgs = sorted(p for p in dwg_dir.rglob("*.dwg") if "AI_PROJECT" not in str(p))
proj_root = corpus
project_files = dwgs[:]
print(f"probing {len(dwgs)} DWGs ...")

nodes: dict[str, DrawingNode] = {}
for d in dwgs:
    rel = str(d.relative_to(proj_root))
    fid = file_id_for(rel)
    # ASCII-only work dir: scripts cannot embed non-ASCII paths (probe.lsp TSV path)
    pr = probe_and_export(cc, d, work / fid, dxf_out=None, timeout_s=300)
    nodes[fid] = DrawingNode(file_id=fid, path=d, rel_path=rel,
                             facts=pr.facts if pr.facts.complete else None,
                             console=pr.console)
    status = "ok" if pr.ok else f"FAIL {pr.error}"
    n_xref = len(pr.facts.xref_blocks()) if pr.facts else 0
    print(f"  {d.name:<18} probe={status}  defs={n_xref} inserts={len(pr.facts.inserts)}")

report = analyze(nodes, project_files)
st = report.stage
print("=" * 70)
print(f"XREF STAGE: {st.status.value}")
for c in st.checks:
    print(f"  check {c.name:<32} {c.status.value:<22} {c.detail}")
for f in st.findings:
    print(f"  finding [{f.severity.value}] {f.code}: {f.message}")
print("metrics:", json.dumps(st.metrics))
print("--- tree ---")
print(report.tree_text)
print(f"definitions={len(report.definitions)} instances={len(report.instances)} "
      f"world_paths={len(report.world_instances)} missing={len(report.missing())}")

# write the Phase-5 mandated outputs
out.mkdir(exist_ok=True)
(out / "xref_graph.json").write_text(json.dumps({
    "generated_by": "cad_ai.xref.analyze",
    "status": report.stage.status.value,
    "definitions": report.definitions,
    "graph": {
        "nodes": [{"id": n, **report.graph.nodes[n]} for n in report.graph.nodes],
        "edges": [{"from": a, "to": b, **report.graph.edges[a, b]}
                  for a, b in report.graph.edges],
    },
    "world_instances": report.world_instances,
}, indent=2, ensure_ascii=False), encoding="utf-8")
(out / "xref_instances.json").write_text(json.dumps(
    report.instances, indent=2, ensure_ascii=False), encoding="utf-8")
(out / "missing_xrefs.json").write_text(json.dumps(
    report.missing(), indent=2, ensure_ascii=False), encoding="utf-8")
print("wrote xref_graph.json, xref_instances.json, missing_xrefs.json")
