"""PHASE 16 - RUN SELF TEST.

Every line is an executed test with a measured result, never a presence
check alone.  SYSTEM STATUS is READY only when every test passes.
"""
from __future__ import annotations

import json
import math
import random
import sqlite3
import tempfile
import time
import traceback
from pathlib import Path

import numpy as np

ARABIC_SAMPLE = "جدار خرساني مسلح ٢٥٠ مم"


def _t_env(ctx) -> tuple[bool, str]:
    from .env_check import run_environment_check
    rep = run_environment_check(run_smoke_test=True)
    ctx["env"] = rep
    by = {c.name: c for c in rep.checks}
    need = ["autocad_selection", "acad_exe", "acad_net_assemblies"]
    bad = [n for n in need if not by[n].status.is_terminal_ok]
    sel = rep.selected_acad
    ctx["cc"] = sel.coreconsole_exe if sel else None
    return (not bad and sel is not None and sel.year >= "2027",
            f"AutoCAD {sel.year if sel else '?'} at {sel.root if sel else '-'}" + (f"; failed: {bad}" if bad else ""))


def _t_core(ctx) -> tuple[bool, str]:
    c = next(c for c in ctx["env"].checks if c.name == "core_console_smoke")
    return c.status.is_terminal_ok, c.detail


def _t_pdf(ctx) -> tuple[bool, str]:
    c = next(c for c in ctx["env"].checks if c.name == "pdf_plotter")
    return c.status.is_terminal_ok, c.detail


def _make_test_dxf(path: Path) -> dict:
    import ezdxf
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 4
    doc.layers.add("T-GEOM", color=1)
    doc.layers.add("T-TEXT", color=3)
    msp = doc.modelspace()
    msp.add_line((0, 0), (100, 0), dxfattribs={"layer": "T-GEOM"})
    msp.add_circle((50, 50), 25, dxfattribs={"layer": "T-GEOM"})
    msp.add_lwpolyline([(0, 0), (10, 0, 0, 0, 1), (10, 10)], dxfattribs={"layer": "T-GEOM"})
    msp.add_text(ARABIC_SAMPLE, height=5, dxfattribs={"layer": "T-TEXT"}).set_placement((0, 120))
    msp.add_mtext("Line 1\\Pسطر ٢", dxfattribs={"layer": "T-TEXT", "char_height": 5}).set_location((0, 140))
    blk = doc.blocks.new("TAGBLK")
    blk.add_attdef("TAG", (0, 0), dxfattribs={"height": 3})
    ins = msp.add_blockref("TAGBLK", (200, 0), dxfattribs={"layer": "T-TEXT"})
    ins.add_attrib("TAG", "باب-١٠١", (200, 0), dxfattribs={"height": 3})
    doc.saveas(path)
    return {"entities": 6, "texts": 2, "attribs": 1}


def _t_dxf_export(ctx) -> tuple[bool, str]:
    from .acad_session import probe_and_export
    from .dxf_reader import collect_facts, read_dxf
    from .fidelity import compare
    w = ctx["work"]
    src = w / "selftest_src.dxf"
    exp = _make_test_dxf(src)
    res = probe_and_export(ctx["cc"], src, w / "probe", w / "probe" / "out.dxf", timeout_s=300)
    ctx["probe"] = res
    if not res.ok:
        return False, f"probe/export failed: {res.error}"
    rd = read_dxf(res.dxf_path)
    fx = collect_facts(rd.doc)
    ctx["dxf_facts"], ctx["dxf_doc"] = fx, rd.doc
    st = compare("selftest", rd, res.facts, fx, res.console)
    ok = st.status.value == "VERIFIED" and len(res.facts.entities) == exp["entities"]
    return ok, (f"AutoCAD exported {rd.doc.dxfversion} ASCII DXF ({rd.size_bytes} B); handle-level fidelity "
                f"{st.status.value}; {len(res.facts.entities)}/{exp['entities']} entities")


def _t_dxf_parse(ctx) -> tuple[bool, str]:
    fx = ctx.get("dxf_facts")
    if fx is None:
        return False, "no DXF from previous test"
    tc = fx.type_counts("Model")
    exp = {"LINE": 1, "CIRCLE": 1, "LWPOLYLINE": 1, "TEXT": 1, "MTEXT": 1, "INSERT": 1}
    return tc == exp, f"ezdxf parsed model space {tc}"


def _t_arabic(ctx) -> tuple[bool, str]:
    res = ctx.get("probe")
    fx = ctx.get("dxf_facts")
    if res is None or fx is None:
        return False, "no AutoCAD round-trip available"
    from .extract import extract
    dwg_t = [t["text"] for t in res.facts.texts.values()]
    dxf_t = [t["text"] for t in fx.texts.values()]
    ex = extract(ctx["dxf_doc"], "SELFTEST", "selftest")
    clean = {t["clean_text"] for t in ex.texts}
    att = [a["value"] for a in res.facts.attribs]
    # EMPTY_TEXT is excluded: the block's ATTDEF legitimately has an empty default
    enc_issues = [i["code"] for t in ex.texts for i in t["issues"] if i["code"] != "EMPTY_TEXT"]
    parts = {"probe TEXT": ARABIC_SAMPLE in dwg_t, "DXF TEXT": ARABIC_SAMPLE in dxf_t,
             "clean TEXT": ARABIC_SAMPLE in clean, "clean MTEXT": "Line 1\nسطر ٢" in clean,
             "probe ATTRIB": att == ["باب-١٠١"], "no encoding issues": not enc_issues}
    failed = [k for k, v in parts.items() if not v]
    return not failed, ("Arabic TEXT/MTEXT/ATTRIB identical in AutoCAD probe, DXF and clean JSON text"
                        if not failed else f"mismatch in: {failed} (issues: {enc_issues})")


def _t_json(ctx) -> tuple[bool, str]:
    from .outputs import write_json
    from .schemas import Chunk
    p = ctx["work"] / "j.json"
    bad = write_json(p, {"a": ARABIC_SAMPLE, "n": float("nan"), "v": [1.0, float("inf")]})
    back = json.loads(p.read_text(encoding="utf-8"))
    ok1 = back["a"] == ARABIC_SAMPLE and back["n"] is None and back["v"] == [1.0, None] and len(bad) == 2
    good = {"schema_version": "1.0", "kind": "entity_chunk", "drawing_id": "D", "chunk_id": "c", "layout": "Model",
            "layer": "0", "entity_count": 1, "bbox": [0, 0, 0, 1, 1, 0], "entities": [{
                "id": "D:1", "support": "SUPPORTED", "flags": [],
                "cad_fact": {"handle": "1", "type": "LINE", "layer": "0", "layout": "Model", "space": "MODEL",
                             "geometry": {"start": [0, 0, 0], "end": [1, 1, 0]}},
                "derived_geometry": {"bbox": [0, 0, 0, 1, 1, 0], "length": 1.414},
                "source": {"drawing_id": "D", "drawing": "d.dwg", "handle": "1", "layer": "0", "layout": "Model"}}]}
    Chunk.model_validate(good)
    rejected = 0
    for mut in ({"entity_count": 2}, {"bbox": [1, 0, 0, 0, 1, 0]}):
        try:
            Chunk.model_validate({**good, **mut})
        except Exception:
            rejected += 1
    bad_coord = json.loads(json.dumps(good))
    bad_coord["entities"][0]["cad_fact"]["geometry"]["start"] = [0, 0]
    try:
        Chunk.model_validate(bad_coord)
    except Exception:
        rejected += 1
    return ok1 and rejected == 3, (f"UTF-8 round-trip ok, NaN/Inf -> null reported ({len(bad)}), "
                                   f"schema rejected {rejected}/3 invalid documents")


def _t_sqlite(ctx) -> tuple[bool, str]:
    from .db import Database
    db = Database(ctx["work"] / "t.db")
    db.upsert_project("P1", ctx["work"], "RUNNING")
    db.checkpoint_done("P1", "F1", "dwg_probe", "abc", "v1", "VERIFIED")
    ok = (db.checkpoint_valid("P1", "F1", "dwg_probe", "abc", "v1")
          and not db.checkpoint_valid("P1", "F1", "dwg_probe", "changed", "v1")
          and not db.checkpoint_valid("P1", "F1", "dwg_probe", "abc", "v2"))
    mode = db.query("PRAGMA journal_mode")[0][0]
    db.close()
    return ok, f"SQLite {sqlite3.sqlite_version}, journal={mode}, checkpoint invalidation by hash/version ok"


def _t_geometry(ctx) -> tuple[bool, str]:
    import ezdxf
    from .extract import extract
    doc = ezdxf.new("R2018")
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0, 0, 0, 1), (10, 0)])                # bulge 1 = semicircle r=5
    msp.add_lwpolyline([(0, 0), (4, 0), (4, 3), (0, 3)], close=True)
    msp.add_circle((0, 0), 2)
    msp.add_arc((0, 0), 10, 0, 90)
    msp.add_line((0, 0), (3, 4))
    msp.add_lwpolyline([(0, 0, 0, 0, 1), (10, 0, 0, 0, 1)], close=True)   # full circle r=5
    msp.add_lwpolyline([(0, 0, 0, 0, 0), (10, 0, 0, 0, -1), (10, 10), (0, 10)], close=True)  # notch
    ex = extract(doc, "G", "g")
    by = {r["cad_fact"]["handle"]: r["derived_geometry"] for r in ex.records}
    vals = list(by.values())
    checks = [
        math.isclose(vals[0]["length"], math.pi * 5, rel_tol=1e-4),
        math.isclose(vals[1]["length"], 14.0, rel_tol=1e-9), math.isclose(vals[1]["area"], 12.0, rel_tol=1e-9),
        math.isclose(vals[2]["area"], math.pi * 4, rel_tol=1e-12),
        math.isclose(vals[3]["length"], 10 * math.pi / 2, rel_tol=1e-12),
        math.isclose(vals[4]["length"], 5.0, rel_tol=1e-12),
        math.isclose(vals[5]["length"], 10 * math.pi, rel_tol=1e-12),
        math.isclose(vals[5]["area"], 25 * math.pi, rel_tol=1e-12),
        # CCW square 10x10 whose bottom edge bulges inward (negative bulge): 100 - 25*pi/2
        math.isclose(vals[6]["area"], 100 - 25 * math.pi / 2, rel_tol=1e-12),
    ]
    names = ["bulge arc length", "rectangle length", "rectangle area", "circle area", "arc length",
             "line length", "2-bulge circle length", "2-bulge circle area", "inward-bulge area"]
    failed = [n for n, c in zip(names, checks) if not c]
    return not failed, (f"{len(checks)}/{len(checks)} closed-form checks (exact bulge arcs and areas)"
                        if not failed else f"failed: {failed}")


def _t_xref(ctx) -> tuple[bool, str]:
    import ezdxf
    from .transforms import apply, compose, decompose_2d, insert_matrix, unit_factor
    doc = ezdxf.new("R2018")
    blk = doc.blocks.new("B", base_point=(5, 7, 0))
    blk.add_line((0, 0), (1, 1))
    msp = doc.modelspace()
    rnd = random.Random(3)
    worst = 0.0
    cases = [((100, 50, 0), 1, 1, 1, 0, (0, 0, 1)),                    # translation
             ((0, 0, 0), 1, 1, 1, 37, (0, 0, 1)),                      # rotation
             ((10, 20, 0), 2.5, 2.5, 2.5, 0, (0, 0, 1)),               # uniform scale
             ((10, 20, 0), 2, -3, 0.5, 15, (0, 0, 1)),                 # non-uniform + mirror
             ((1, 2, 3), 1.2, 0.7, 1, 210, (0.3, -0.4, 0.866))]        # arbitrary OCS
    for _ in range(20):
        cases.append(((rnd.uniform(-1e5, 1e5), rnd.uniform(-1e5, 1e5), 0), rnd.uniform(0.1, 5),
                      rnd.uniform(0.1, 5), 1, rnd.uniform(0, 360), (0, 0, 1)))
    for ins, sx, sy, sz, rot, n in cases:
        e = msp.add_blockref("B", ins, dxfattribs={"xscale": sx, "yscale": sy, "zscale": sz, "rotation": rot,
                                                   "extrusion": n})
        oracle = np.array([list(r) for r in e.matrix44().rows()]).T   # ezdxf uses row vectors
        mine = insert_matrix(ins, sx, sy, sz, math.radians(rot), n, (5, 7, 0))
        worst = max(worst, float(np.max(np.abs(oracle - mine)) / max(1.0, np.max(np.abs(oracle)))))
    # nested: parent(rot 90, s2, t(100,0)) o child(t(10,0)) maps (1,0) -> (100,22)
    m = compose(insert_matrix((100, 0, 0), 2, 2, 2, math.pi / 2), insert_matrix((10, 0, 0)))
    nested_ok = np.allclose(apply(m, (1, 0, 0)), (100, 22, 0))
    multi_ok = not np.allclose(insert_matrix((0, 0, 0)), insert_matrix((5, 0, 0)))
    d = decompose_2d(insert_matrix((3, 4, 0), 2, 2, 2, math.radians(30)))
    dec_ok = math.isclose(d["rotation_deg"], 30) and np.allclose(d["scale"], [2, 2, 2])
    uf = unit_factor(4, 1)
    units_ok = math.isclose(uf, 1 / 25.4)
    ok = worst < 1e-9 and nested_ok and multi_ok and dec_ok and units_ok
    return ok, (f"{len(cases)} transforms vs ezdxf oracle (max rel err {worst:.1e}); nested, multiple insertion, "
                f"decomposition, mm->inch factor {'ok' if ok else 'FAILED'}")


def _t_spatial(ctx) -> tuple[bool, str]:
    from .spatial import SpatialIndex
    recs = []
    rnd = random.Random(9)
    for i in range(2000):
        x, y = rnd.uniform(0, 1000), rnd.uniform(0, 1000)
        t = "TEXT" if i % 10 == 0 else "LINE"
        recs.append({"cad_fact": {"handle": f"H{i}", "type": t, "layer": "L", "layout": "Model"},
                     "derived_geometry": {"bbox": [x, y, 0, x + 5, y + 5, 0]}})
    idx = SpatialIndex.build(ctx["work"] / "sp", recs, {})
    q = idx.in_bbox(100, 100, 300, 300)
    brute = {r["cad_fact"]["handle"] for r in recs if not (r["derived_geometry"]["bbox"][3] < 100 or
                                                         r["derived_geometry"]["bbox"][0] > 300 or
                                                         r["derived_geometry"]["bbox"][4] < 100 or
                                                         r["derived_geometry"]["bbox"][1] > 300)}
    near = idx.text_nearest_entity("H5")
    idx.close()
    idx2 = SpatialIndex.load(ctx["work"] / "sp")
    persisted = len(idx2.in_bbox(100, 100, 300, 300)) == len(q)
    idx2.close()
    ok = {e["handle"] for e in q} == brute and near and near[0]["type"] == "TEXT" and persisted
    return bool(ok), f"bbox query {len(q)} == brute force {len(brute)}; nearest-text and persisted reload ok"


TESTS = [("AutoCAD API", _t_env), ("Core Console", _t_core), ("DXF export", _t_dxf_export),
         ("DXF parser", _t_dxf_parse), ("PDF plotting", _t_pdf), ("Arabic text", _t_arabic),
         ("JSON validation", _t_json), ("SQLite", _t_sqlite), ("Geometry math", _t_geometry),
         ("XREF matrices", _t_xref), ("Spatial index", _t_spatial)]


def run_selftest(out_dir: Path | None = None, print_fn=None, on_result=None) -> dict:
    work = Path(tempfile.mkdtemp(prefix="cadaip_selftest_"))
    ctx = {"work": work}
    results = []
    for name, fn in TESTS:
        t0 = time.perf_counter()
        try:
            ok, detail = fn(ctx)
            tb = None
        except Exception as exc:
            ok, detail, tb = False, f"{type(exc).__name__}: {exc}", traceback.format_exc()
        r = {"test": name, "result": "PASS" if ok else "FAIL", "detail": detail,
             "seconds": round(time.perf_counter() - t0, 2), "traceback": tb}
        results.append(r)
        if print_fn:
            print_fn(f"{name + ' ':.<22} {r['result']}   {detail}")
        if on_result:
            on_result(r)
    status = "READY" if all(r["result"] == "PASS" for r in results) else "NOT READY"
    rep = {"system_status": status, "results": results, "work_dir": str(work),
           "generated": time.strftime("%Y-%m-%d %H:%M:%S")}
    if print_fn:
        print_fn(f"\nSYSTEM STATUS: {status}")
    target = (out_dir or Path.cwd()) / "selftest_report.json"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(rep, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        rep["report"] = str(target)
    except OSError:
        pass
    return rep
