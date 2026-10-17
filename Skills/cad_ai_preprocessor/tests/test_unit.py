"""Unit tests that need no AutoCAD."""
import json
import math
import random
from pathlib import Path

import ezdxf
import numpy as np
import pymupdf
import pytest

from cad_ai.acad_session import minify_lisp, parse_console_messages, parse_probe_tsv
from cad_ai.extract import bulge_metrics, extract
from cad_ai.outputs import chunk_records, write_json
from cad_ai.pdf_check import validate_pdf
from cad_ai.scanner import scan_project
from cad_ai.schemas import Chunk, ProjectGraph
from cad_ai.semantics import detect_revisions, extract_title_block, filename_revision
from cad_ai.spatial import SpatialIndex
from cad_ai.text_quality import assess, clean_text
from cad_ai.transforms import apply, compose, decompose_2d, insert_matrix, unit_factor
from cad_ai.units import determine_units


# ------------------------------------------------------------- transforms
def _oracle(ins, sx, sy, sz, rot, n, base=(0, 0, 0)):
    doc = ezdxf.new()
    doc.blocks.new("B", base_point=base)
    e = doc.modelspace().add_blockref("B", ins, dxfattribs={"xscale": sx, "yscale": sy, "zscale": sz,
                                                            "rotation": rot, "extrusion": n})
    return np.array([list(r) for r in e.matrix44().rows()]).T


@pytest.mark.parametrize("case", [
    ("translation", (100, 50, 0), 1, 1, 1, 0, (0, 0, 1)),
    ("rotation", (0, 0, 0), 1, 1, 1, 33, (0, 0, 1)),
    ("uniform_scaling", (5, 5, 0), 3, 3, 3, 0, (0, 0, 1)),
    ("non_uniform_scaling", (5, 5, 0), 2, 0.5, 1, 0, (0, 0, 1)),
    ("mirror", (0, 0, 0), -1, 1, 1, 10, (0, 0, 1)),
    ("ocs", (1, 2, 3), 1, 2, 1, 120, (0.2, 0.3, 0.93)),
])
def test_insert_matrix_matches_ezdxf(case):
    _, ins, sx, sy, sz, rot, n = case
    m = insert_matrix(ins, sx, sy, sz, math.radians(rot), n, (7, -3, 0))
    assert np.allclose(m, _oracle(ins, sx, sy, sz, rot, n, (7, -3, 0)), atol=1e-9)


def test_nested_and_multiple_insertion():
    parent = insert_matrix((100, 0, 0), 2, 2, 2, math.pi / 2)
    child = insert_matrix((10, 0, 0))
    assert np.allclose(apply(compose(parent, child), (1, 0, 0)), (100, 22, 0))
    a, b = insert_matrix((0, 0, 0)), insert_matrix((800, 50, 0))
    assert np.allclose(apply(b, (0, 0, 0)), (800, 50, 0)) and not np.allclose(a, b)
    d = decompose_2d(compose(parent, child))
    assert math.isclose(d["rotation_deg"], 90) and np.allclose(d["scale"], [2, 2, 2])


def test_unit_factor():
    assert math.isclose(unit_factor(4, 1), 1 / 25.4)
    assert math.isclose(unit_factor(6, 4), 1000)
    assert unit_factor(0, 4) is None


# ------------------------------------------------------------- lisp / probe
def test_minify_lisp_rejects_backslash_and_unbalanced():
    assert minify_lisp('(defun f () ; c\n (princ "a"))\n(f)') == ['(defun f () (princ "a"))', "(f)"]
    with pytest.raises(ValueError):
        minify_lisp('(princ "a\\n")')
    with pytest.raises(ValueError):
        minify_lisp("(a (b)")


def test_parse_probe_tsv_and_completeness(tmp_path):
    p = tmp_path / "p.tsv"
    p.write_text("BEGIN\tcadai-probe\t1\nH\tINSUNITS\t4\nE\t2A\tLINE\tModel\t0\n"
                 "T\t2B\tTEXT\tجدار\nE\t2B\tTEXT\tModel\tA\nEND\t2\n", encoding="utf-8")
    f = parse_probe_tsv(p)
    assert f.complete and f.header["INSUNITS"] == "4" and f.texts["2B"]["text"] == "جدار"
    p.write_text("BEGIN\tcadai-probe\t1\nE\t2A\tLINE\tModel\t0\n", encoding="utf-8")
    assert not parse_probe_tsv(p).complete


def test_console_messages():
    c = parse_console_messages('Resolve Xref "G": .\\G.dwg\n"G" loaded: C:\\p\\G.dwg\n"X.dwg" cannot be found.\n'
                               'Substituting [simplex.shx] for [foo.shx].\n'
                               'Breaking circular reference from "B" to "current drawing".')
    assert c["xref_loaded"][0]["name"] == "G" and c["xref_not_found"] == ["X.dwg"]
    assert c["font_substitutions"][0]["original"] == "foo.shx" and c["circular_broken"][0]["name"] == "B"


# ------------------------------------------------------------- text
@pytest.mark.parametrize("raw,typ,clean,codes", [
    (r"\A1;R.C. WALL\P250mm", "MTEXT", "R.C. WALL\n250mm", []),
    ("%%c250 @ %%p0.5", "TEXT", "Ø250 @ ±0.5", []),
    (r"خط\Pقطر ٢٥٠ مم", "MTEXT", "خط\nقطر ٢٥٠ مم", []),
    ("Ø¬Ø¯Ø§Ø±", "TEXT", "Ø¬Ø¯Ø§Ø±", ["GARBLED_ENCODING"]),
    ("ﺟﺪﺍﺭ", "TEXT", "ﺟﺪﺍﺭ", ["ARABIC_PRESENTATION_FORMS"]),
    ("a\ufffdb", "TEXT", "a\ufffdb", ["REPLACEMENT_CHARACTER"]),
    ("", "TEXT", "", ["EMPTY_TEXT"]),
])
def test_text_clean_and_quality(raw, typ, clean, codes):
    c = clean_text(raw, typ)
    assert c == clean
    assert [i.code for i in assess(raw, c)] == codes


# ------------------------------------------------------------- units
def test_units_evidence_and_conflicts():
    u = determine_units({"INSUNITS": "4", "MEASUREMENT": "1"}, [])
    assert u["unit"] == "mm" and u["confidence"] == 1.0 and "INSUNITS=4" in u["evidence"]
    t = [{"entity_type": "TEXT", "clean_text": "ALL DIMENSIONS ARE IN METRES", "source": {"handle": "1"}}]
    u = determine_units({"INSUNITS": "4"}, t)
    assert u["unit"] == "mm" and u["confidence"] == 0.5 and u["conflicts"]
    u = determine_units({"INSUNITS": "0"}, [])
    assert u["unit"] in ("unitless", "unknown") and u["confidence"] == 0.0
    u = determine_units({"INSUNITS": "0"}, [{"entity_type": "TEXT", "clean_text": "الأبعاد بالمليمتر",
                                            "source": {"handle": "2"}}])
    assert u["unit"] == "mm" and "inferred" in u["method"]


# ------------------------------------------------------------- geometry
def test_bulge_metrics_exact():
    ln, ar = bulge_metrics([(0, 0, 1), (10, 0, 1)], True)
    assert math.isclose(ln, 10 * math.pi) and math.isclose(ar, 25 * math.pi)
    ln, ar = bulge_metrics([(0, 0, 0), (4, 0, 0), (4, 3, 0), (0, 3, 0)], True)
    assert math.isclose(ln, 14) and math.isclose(ar, 12)


def test_geometry_sanity_flags():
    doc = ezdxf.new()
    msp = doc.modelspace()
    for i in range(10):
        msp.add_line((i, 0), (i + 1, 1))
    msp.add_line((5, 5), (5, 5))
    msp.add_lwpolyline([(0, 0), (1, 1), (1, 0), (0, 1)], close=True)
    msp.add_line((1e9, 1e9), (1e9 + 1, 1e9))
    ex = extract(doc, "D", "d.dwg")
    s = ex.stats["sanity_counts"]
    assert s.get("ZERO_LENGTH") == 1 and s.get("SELF_INTERSECTION") == 1
    assert s.get("EXTREME_COORDINATE") == 1 and s.get("DISTANT_ENTITY") == 1


# ------------------------------------------------------------- json / schemas
def test_write_json_rejects_nan(tmp_path):
    bad = write_json(tmp_path / "a.json", {"x": float("nan")})
    assert bad == ["$.x"] and json.loads((tmp_path / "a.json").read_text())["x"] is None


def test_chunking_and_schema():
    doc = ezdxf.new()
    msp = doc.modelspace()
    for i in range(12):
        msp.add_line((i, 0), (i, 1), dxfattribs={"layer": "A" if i % 2 else "B"})
    ex = extract(doc, "D", "d.dwg")
    chunks = chunk_records("D", ex.records, max_per_chunk=4)
    assert sum(c["entity_count"] for c in chunks) == 12 and max(c["entity_count"] for c in chunks) <= 4
    for c in chunks:
        c.pop("type_counts")
        Chunk.model_validate(json.loads(json.dumps(c)))
    with pytest.raises(Exception):
        ProjectGraph.model_validate({"schema_version": "1.0", "kind": "project_graph",
                                     "nodes": [{"id": "a", "kind": "drawing"}],
                                     "edges": [{"source": "a", "target": "missing", "relation": "x"}]})


# ------------------------------------------------------------- pdf
def test_pdf_blank_and_content(tmp_path):
    blank = pymupdf.open()
    blank.new_page(width=842, height=595)
    blank.save(tmp_path / "blank.pdf")
    v = validate_pdf(tmp_path / "blank.pdf", 1, (297, 210))
    assert v["status"] != "VERIFIED" and any("BLANK" in s for s in v["suspicious"])
    doc = pymupdf.open()
    pg = doc.new_page(width=842, height=595)
    pg.draw_line((50, 50), (700, 500), color=(1, 1, 0), width=0.3)   # thin yellow line
    for i in range(10):
        pg.draw_rect(pymupdf.Rect(60 + i * 20, 60, 70 + i * 20, 70), color=(1, 1, 0))
    doc.save(tmp_path / "ok.pdf")
    assert validate_pdf(tmp_path / "ok.pdf", 1, (297, 210))["status"] == "VERIFIED"
    assert validate_pdf(tmp_path / "ok.pdf", 1, (420, 297))["status"] == "REQUIRES_REVIEW"


# ------------------------------------------------------------- semantics
def test_revision_contradiction_and_title_block():
    assert filename_revision("S-201_RevB") == ("S-201", "B")
    mk = lambda rel, rev: {"drawing_id": rel, "rel_path": rel, "sha256": rel, "mtime": 0, "title_block": {
        "fields": {"drawing_number": {"value": "S-201"}, "revision": {"value": rev}, "date": {"value": None}}}}
    r = detect_revisions([mk("S-201_RevA.dwg", "A"), mk("S-201_RevB.dwg", "A"), mk("S-201_RevC.dwg", "C")])
    g = r["groups"][0]
    assert g["latest"] is None and any("says revision B" in c for c in g["contradictions"])
    texts = [{"entity_type": "ATTRIB", "tag": t, "clean_text": v, "block": "TB",
              "source": {"handle": h, "parent_handle": "P", "layout": "SHEET"}}
             for h, t, v in (("1", "DWG_NO", "S-201"), ("2", "REV", "B"), ("3", "TITLE", "BEAM"),
                             ("4", "DRAWN", ""))]
    tb = extract_title_block(texts)
    f = tb["fields"]
    assert f["drawing_number"]["value"] == "S-201" and f["revision"]["source"]["handle"] == "2"
    assert f["designer"]["value"] is None and f["designer"]["reason"]
    assert f["contractor"]["value"] is None and "no title-block" in f["contractor"]["reason"]


# ------------------------------------------------------------- scanner
def test_scanner_counts_duplicates_unicode(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    (tmp_path / "a" / "PLAN.dwg").write_bytes(b"one")
    (tmp_path / "b" / "PLAN.dwg").write_bytes(b"two")
    (tmp_path / "copy.dwg").write_bytes(b"one")
    (tmp_path / "مخطط.dwg").write_bytes(b"three")
    out = tmp_path / "out"
    out.mkdir()
    (out / "x.json").write_text("{}")
    rep = scan_project(tmp_path, exclude_dirs=[out])
    v = rep.validation
    assert v.discovered_total == v.indexed_total == 4 and v.matched
    assert rep.duplicates.same_name_diff_content and rep.duplicates.identical_content
    assert any(r.filename == "مخطط.dwg" for r in rep.records)


# ------------------------------------------------------------- spatial
def test_spatial_index(tmp_path):
    rnd = random.Random(1)
    recs = []
    for i in range(500):
        x, y = rnd.uniform(0, 100), rnd.uniform(0, 100)
        recs.append({"cad_fact": {"handle": str(i), "type": "TEXT" if i % 7 == 0 else "INSERT",
                                  "layer": "0", "layout": "Model"},
                     "derived_geometry": {"bbox": [x, y, 0, x + 1, y + 1, 0]}})
    idx = SpatialIndex.build(tmp_path / "s", recs, {})
    got = {e["handle"] for e in idx.blocks_in_area(10, 10, 40, 40)}
    exp = {r["cad_fact"]["handle"] for r in recs if r["cad_fact"]["type"] == "INSERT"
           and not (r["derived_geometry"]["bbox"][3] < 10 or r["derived_geometry"]["bbox"][0] > 40
                    or r["derived_geometry"]["bbox"][4] < 10 or r["derived_geometry"]["bbox"][1] > 40)}
    assert got == exp
    assert idx.text_nearest_entity("1")[0]["type"] == "TEXT"
    idx.close()
    empty = SpatialIndex.build(tmp_path / "e", [], {})
    assert empty.in_bbox(0, 0, 1, 1) == []
    empty.close()


# ------------------------------------------------------------- environment
def test_probe_lisp_check(monkeypatch, tmp_path):
    from cad_ai import acad_session
    from cad_ai.env_check import check_probe_lisp
    ok = check_probe_lisp()
    assert ok.status.value == "VERIFIED", ok.detail
    monkeypatch.setattr("cad_ai.acad_session.LISP_DIR", tmp_path)
    missing = check_probe_lisp()
    assert missing.status.value == "FAILED" and "probe.lsp" in missing.detail
