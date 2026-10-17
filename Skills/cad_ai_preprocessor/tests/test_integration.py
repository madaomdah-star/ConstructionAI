"""End-to-end tests on the real fixture project with AutoCAD 2027.

One pipeline run (plus a resume run) is shared by all tests; each test
checks one item of the specification's TESTING list against the outputs.
"""
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.acad


def _doc(out: Path, rel_contains: str) -> dict:
    for p in (out / "03_JSON").glob("*/drawing.json"):
        d = json.loads(p.read_text(encoding="utf-8"))
        if d["source"]["rel_path"].replace("\\", "/").endswith(rel_contains):
            return d
    raise AssertionError(f"no drawing.json for {rel_contains}")


def _texts(out: Path, doc: dict) -> list[dict]:
    return json.loads((out / doc["outputs"]["texts"]).read_text(encoding="utf-8"))["texts"]


def _codes(doc: dict) -> set[str]:
    return {f["code"] for f in doc["findings"]}


def _xdefs(run) -> list[dict]:
    return json.loads((run["out"] / "06_XREF" / "xref_definitions.json").read_text(encoding="utf-8"))["definitions"]


def _inst(run) -> dict:
    return json.loads((run["out"] / "06_XREF" / "xref_instances.json").read_text(encoding="utf-8"))


def test_sources_never_modified(pipeline_run):
    assert pipeline_run["before"] == pipeline_run["after"]


def test_verdict_and_reasons(pipeline_run):
    _, res = pipeline_run["first"]
    acc = json.loads((pipeline_run["out"] / "00_MANIFEST" / "final_acceptance.json").read_text(encoding="utf-8"))
    assert res["verdict"] == "PROJECT REQUIRES REVIEW"           # corrupt + missing XREFs exist
    assert any("CORRUPT.dwg" in r for r in acc["reasons"])
    must_pass = {"all_selected_drawings_processed", "all_files_have_status", "all_xrefs_accounted_for",
                 "all_missing_xrefs_reported", "all_produced_dxfs_parse", "all_json_passes_schema_validation",
                 "all_pdfs_open", "all_expected_layouts_accounted_for", "units_recorded",
                 "unsupported_entities_reported", "text_quality_problems_reported", "output_links_valid",
                 "source_traceability_intact", "project_graph_internally_valid", "no_unhandled_exceptions",
                 "no_unexplained_entity_count_mismatch", "source_files_unchanged", "no_silent_skipped_files"}
    status = {c["name"]: c["status"] for c in acc["checks"]}
    assert {k for k in must_pass if status.get(k) != "VERIFIED"} == set()


def test_simple_dwg(pipeline_run):
    d = _doc(pipeline_run["out"], "01_ARCH/SIMPLE.dwg")
    assert d["stage_status"]["dxf_export"] == "VERIFIED"
    assert d["completeness"]["geometry_extraction"] == 1.0 and d["completeness"]["text_extraction"] == 1.0
    assert d["units"]["unit"] == "mm" and d["units"]["confidence"] == 1.0
    c = _codes(d)
    assert {"GEOMETRY_ZERO_LENGTH", "GEOMETRY_SELF_INTERSECTION", "GEOMETRY_DISTANT_ENTITY",
            "CONTENT_TOO_SMALL_ON_SHEET"} <= c
    t = {x["clean_text"] for x in _texts(pipeline_run["out"], d)}
    assert "R.C. WALL\n250mm THK\nSEE DETAIL 5/A-301" in t and {"D-101", "D-102"} <= t


def test_nested_xref_overlay_attachment_multiple(pipeline_run):
    defs = [x for x in _xdefs(pipeline_run) if x["host_drawing"].endswith("XREF_HOST.dwg")]
    by = {x["xref_name"]: x for x in defs}
    assert by["MID"]["reference_type"] == "overlay" and by["DOORS"]["reference_type"] == "attachment"
    assert by["DOORS"]["instance_count"] == 2 and by["MID"]["status"] == "RESOLVED"
    assert by["GRID"]["is_direct"] is False                 # nested through MID
    assert by["GRID"]["loaded_entity_count"] == by["GRID"]["child_model_entity_count"] == 18


def test_rotation_scaling_nested_transform_units(pipeline_run):
    inst = _inst(pipeline_run)
    host_doors = [i for i in inst["instances"] if i["xref_name"] == "DOORS"]
    rotated = [i for i in host_doors if abs(i["rotation_deg"] - 15) < 1e-6]
    assert rotated and all(abs(s - 2) < 1e-9 for s in rotated[0]["implied_user_scale"])
    assert abs(rotated[0]["unit_conversion_factor"] - 1 / 25.4) < 1e-15
    grid_world = [w for w in inst["world_instances"] if w["xref_name"] == "GRID" and w["depth"] == 2]
    assert grid_world and abs(grid_world[0]["decomposed"]["scale"][0] - 1 / 25.4) < 1e-12


def test_missing_and_nested_missing_xref(pipeline_run):
    out = pipeline_run["out"]
    miss = json.loads((out / "06_XREF" / "missing_xrefs.json").read_text(encoding="utf-8"))["missing"]
    names = {(m["host_drawing"].replace("\\", "/"), m["xref_name"]) for m in miss}
    assert ("03_BROKEN/MISSING_HOST.dwg", "GHOST") in names and ("03_BROKEN/NM_MID.dwg", "GHOST2") in names
    assert _doc(out, "MISSING_HOST.dwg")["status"] == "INCOMPLETE"
    tree = (out / "06_XREF" / "xref_tree.txt").read_text(encoding="utf-8")
    assert "GHOST2  [MISSING]" in tree and "NM_MID.dwg" in tree


def test_unloaded_xref(pipeline_run):
    x = [d for d in _xdefs(pipeline_run) if d["host_drawing"].endswith("UNLOADED_HOST.dwg")
         and d["xref_name"] == "DOORS"][0]
    assert x["status"] == "UNLOADED" and x["autocad_state"] == "unloaded" and x["found"]


def test_circular_xref(pipeline_run):
    g = json.loads((pipeline_run["out"] / "06_XREF" / "xref_graph.json").read_text(encoding="utf-8"))
    assert g["cycles"] and len(g["cycles"][0]) == 2
    d = _doc(pipeline_run["out"], "CIRC_A.dwg")
    assert "DXF_CIRCULAR_XREF_DROPPED" in _codes(d) and d["status"] != "VERIFIED"


def test_different_units(pipeline_run):
    out = pipeline_run["out"]
    assert _doc(out, "05_UNITS/INCH.dwg")["units"]["unit"] == "inch"
    u = _doc(out, "05_UNITS/UNITLESS.dwg")["units"]
    assert u["unit"] in ("unitless", "unknown") and u["confidence"] == 0.0
    assert _doc(out, "01_ARCH/MULTILAYOUT.dwg")["units"]["unit"] == "m"


def test_model_paper_multiple_layouts(pipeline_run):
    d = _doc(pipeline_run["out"], "MULTILAYOUT.dwg")
    plots = {p["layout"]: p for p in d["outputs"]["pdf"]}
    for name, size in (("A1-SHEET", [841, 594]), ("A2-SHEET", [594, 420]), ("A3-SHEET", [420, 297])):
        p = plots[name]
        assert p["status"] == "VERIFIED"
        pg = p["validation"]["pages"][0]
        assert abs(pg["width_mm"] - size[0]) < 1.5 and abs(pg["height_mm"] - size[1]) < 1.5
    assert plots["Model"]["status"] == "VERIFIED" and plots["Layout1"]["status"] == "NOT_PLOTTED"
    spaces = {c["layout"] for c in d["chunks"]}
    assert {"Model", "A1-SHEET", "A2-SHEET", "A3-SHEET"} <= spaces
    tb = d["ai_inference"]["title_block"]["fields"]
    assert tb["drawing_title"]["value"].startswith("GENERAL ARRANGEMENT") and tb["drawing_title"]["kind"] == "CAD_FACT"


def test_arabic_text_and_unicode_filename(pipeline_run):
    out = pipeline_run["out"]
    d = _doc(out, "ARABIC.dwg")
    t = {x["clean_text"] for x in _texts(out, d)}
    assert "جدار خرساني مسلح" in t and "خط التصريف الرئيسي\nقطر ٢٥٠ مم\nLevel -2.50" in t
    u = _doc(out, "مخطط_معماري.dwg")
    assert u["stage_status"]["dxf_export"] == "VERIFIED" and u["source"]["rel_path"].endswith("مخطط_معماري.dwg")


def test_missing_shx(pipeline_run):
    d = _doc(pipeline_run["out"], "MISSING_SHX.dwg")
    f = [f for f in d["findings"] if f["code"] == "FONT_MISSING"]
    assert f and "missing_font_xyz.shx" in f[0]["message"]
    assert "Ø250 PIPE" in " ".join(x["clean_text"] for x in _texts(pipeline_run["out"], d))


def test_unsupported_custom_object(pipeline_run):
    d = _doc(pipeline_run["out"], "CUSTOM_OBJ.dxf")
    f = [f for f in d["findings"] if f["code"] == "UNSUPPORTED_OBJECT"]
    assert f and f[0]["affected"]["class"] == "ACME_CUSTOM_WALL" and f[0]["affected"]["handle"] == "FFFF0"


def test_huge_drawing_chunked(pipeline_run):
    d = _doc(pipeline_run["out"], "LARGE.dwg")
    assert sum(c["entity_count"] for c in d["chunks"]) == 120000
    assert max(c["entity_count"] for c in d["chunks"]) <= 5000
    assert d["stage_status"]["dxf_export"] == "VERIFIED"


def test_corrupt_and_empty(pipeline_run):
    out = pipeline_run["out"]
    c = _doc(out, "CORRUPT.dwg")
    assert c["status"] == "FAILED" and "DWG_PROBE_FAILED" in _codes(c)
    e = _doc(out, "EMPTY.dwg")
    assert e["status"] == "VERIFIED"
    assert all(p["status"] == "NOT_PLOTTED" and p["reason"] for p in e["outputs"]["pdf"])


def test_same_name_different_content(pipeline_run):
    p, _ = pipeline_run["first"]
    codes = {f.code for f in p.gates["project_discovery"].findings}
    assert "SAME_NAME_DIFFERENT_CONTENT" in codes and "IDENTICAL_CONTENT_DIFFERENT_NAMES" in codes


def test_revision_contradiction(pipeline_run):
    r = json.loads((pipeline_run["out"] / "00_MANIFEST" / "revisions.json").read_text(encoding="utf-8"))
    g = [g for g in r["groups"] if g["group"] == "S-201"][0]
    assert g["latest"] is None and any("RevB" in c and "title block says A" in c for c in g["contradictions"])


def test_cross_format_and_samples(pipeline_run):
    out = pipeline_run["out"]
    cf = json.loads((out / "08_QA" / "cross_format.json").read_text(encoding="utf-8"))
    bad = [c["name"] for c in cf["checks"] if c["status"] != "VERIFIED"]
    assert bad == ["03_BROKEN\\CORRUPT.dwg"]
    sv = json.loads((out / "08_QA" / "sample_validation.json").read_text(encoding="utf-8"))
    roles = {s["role"]: s for s in sv["samples"]}
    assert set(roles) == {"simple", "complex", "with_xrefs", "many_layouts", "arabic_text", "large"}
    assert all(s["status"] == "VERIFIED" for s in sv["samples"])


def test_spatial_index_query(pipeline_run):
    from cad_ai.spatial import SpatialIndex
    out = pipeline_run["out"]
    d = _doc(out, "01_ARCH/SIMPLE.dwg")
    idx = SpatialIndex.load(out / d["outputs"]["spatial_index"])
    try:
        blocks = idx.blocks_in_area(0, 0, 1000, 500)
        assert len(blocks) == 2
        near = idx.text_nearest_entity(blocks[0]["handle"])
        assert near and near[0]["type"] in ("TEXT", "MTEXT", "ATTRIB")
    finally:
        idx.close()


def test_resume_reuses_verified_work(pipeline_run):
    p2, r2 = pipeline_run["resume"]
    reused = [d for d in p2.drawings.values() if d.reused_checkpoint]
    assert len(reused) == len(p2.drawings) - 1          # everything except the corrupt file
    assert r2["dashboard"] == pipeline_run["first"][1]["dashboard"]
