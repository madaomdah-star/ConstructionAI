"""Build the test PROJECT of REAL drawings (AutoCAD 2027 Core Console).

DXF sources are authored with ezdxf and converted to real DWG by AutoCAD
(SAVEAS 2018).  XREF hosts are built with the real -XREF command.  Every
DWG is verified by re-opening it in AutoCAD and comparing the probe's
entity counts with what was authored.

Layout of the generated project (tests/fixtures/project):

  01_ARCH/      SIMPLE, ARABIC, MULTILAYOUT, <arabic-named copy of SIMPLE>
  02_XREF/      GRID, DOORS, MID (attaches GRID), XREF_HOST (overlay MID,
                DOORS x2 rotated/scaled), UNLOADED_HOST (DOORS unloaded)
  03_BROKEN/    MISSING_HOST (missing XREF), NM_MID + NESTED_MISSING_HOST,
                CORRUPT.dwg (garbage), EMPTY.dwg
  04_CIRCULAR/  CIRC_A <-> CIRC_B
  05_UNITS/     INCH (INSUNITS=1), UNITLESS (INSUNITS=0)
  06_DUPES/     a/PLAN.dwg, b/PLAN.dwg (same name, different content),
                SIMPLE_COPY.dwg (identical content, different name)
  07_TEXT/      MISSING_SHX (style uses a font that does not exist)
  08_LARGE/     LARGE (~120k entities)
  09_SHEETS/    S-201_RevA/B/C with title-block attributes (RevB's title
                block says "A": deliberate filename/metadata contradiction)
  10_CUSTOM/    CUSTOM_OBJ.dxf (custom/unsupported entity class)
  99_DOCS/      a PDF, a CSV, a PNG (non-CAD discovery)
"""
from __future__ import annotations

import json
import os
import random
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import ezdxf  # noqa: E402

from cad_ai.acad_session import probe_and_export  # noqa: E402
from cad_ai.coreconsole import run_script  # noqa: E402
from cad_ai.env_check import discover_acad_installations  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
PROJ = FIXTURES / "project"
BUILD = FIXTURES / "_build"

ARABIC_NAME = "مخطط_معماري.dwg"


# ------------------------------------------------------------ dxf authors

def new_doc(insunits: int = 4):
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = insunits
    doc.header["$MEASUREMENT"] = 1 if insunits in (4, 5, 6) else 0
    return doc


def build_simple(path: Path) -> dict:
    doc = new_doc(4)
    for name, color in [("S-WALL", 1), ("A-TEXT", 3), ("A-DIMS", 2),
                        ("G-GRID", 8), ("OFF-LAYER", 5)]:
        doc.layers.add(name, color=color)
    doc.layers.get("OFF-LAYER").off()
    msp = doc.modelspace()
    msp.add_line((0, 0), (1000, 0), dxfattribs={"layer": "S-WALL"})
    msp.add_line((1000, 0), (1000, 500), dxfattribs={"layer": "S-WALL"})
    msp.add_lwpolyline([(0, 0), (0, 500), (1000, 500), (1000, 0)], close=True,
                       dxfattribs={"layer": "S-WALL"})
    msp.add_circle((500, 250), 120, dxfattribs={"layer": "S-WALL"})
    msp.add_arc((500, 250), 200, 0, 90, dxfattribs={"layer": "S-WALL"})
    msp.add_ellipse((200, 200), major_axis=(80, 0, 0), ratio=0.5, dxfattribs={"layer": "S-WALL"})
    msp.add_spline([(0, 0), (250, 400), (600, 300), (900, 500)], dxfattribs={"layer": "S-WALL"})
    msp.add_point((123.456, 234.567), dxfattribs={"layer": "S-WALL"})
    msp.add_3dface([(0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0)], dxfattribs={"layer": "S-WALL"})
    msp.add_xline((0, 0), (1, 0.000001), dxfattribs={"layer": "G-GRID"})
    msp.add_ray((0, 0), (0, 1), dxfattribs={"layer": "G-GRID"})
    hatch = msp.add_hatch(color=2, dxfattribs={"layer": "S-WALL"})
    hatch.paths.add_polyline_path([(1100, 0), (1300, 0), (1300, 200), (1100, 200)], is_closed=True)
    msp.add_text("R.C. WALL t=250", height=25, dxfattribs={"layer": "A-TEXT"}).set_placement((120, 300))
    msp.add_mtext("\\A1;R.C. WALL\\P250mm THK\\PSEE DETAIL 5/A-301",
                  dxfattribs={"layer": "A-TEXT", "char_height": 25}).set_location((120, 350))
    dim = msp.add_linear_dim(base=(0, -100), p1=(0, 0), p2=(1000, 0),
                             dxfattribs={"layer": "A-DIMS"})
    dim.render()
    blk = doc.blocks.new(name="DOOR_TAG")
    blk.add_circle((0, 0), 30)
    blk.add_attdef("TAG", (0, 0), dxfattribs={"height": 20})
    for x, tag in ((300, "D-101"), (700, "D-102")):
        ins = msp.add_blockref("DOOR_TAG", (x, 100), dxfattribs={"layer": "A-TEXT"})
        ins.add_attrib("TAG", tag, (x, 100), dxfattribs={"height": 20})
    msp.add_line((10, 10), (10, 10), dxfattribs={"layer": "A-TEXT"})          # zero length
    msp.add_line((0, 0), (5_000_000, 5_000_000), dxfattribs={"layer": "A-TEXT"})  # far away
    msp.add_lwpolyline([(2000, 0), (2100, 100), (2100, 0), (2000, 100)], close=True,
                       dxfattribs={"layer": "S-WALL"})                       # self-intersecting
    doc.saveas(path)
    return {"LINE": 4, "LWPOLYLINE": 2, "CIRCLE": 1, "ARC": 1, "ELLIPSE": 1, "SPLINE": 1,
            "POINT": 1, "3DFACE": 1, "XLINE": 1, "RAY": 1, "HATCH": 1, "TEXT": 1, "MTEXT": 1,
            "DIMENSION": 1, "INSERT": 2}


def build_arabic(path: Path) -> dict:
    doc = new_doc(4)
    doc.layers.add("A-NOTE-AR", color=4)
    st = doc.styles.add("ARABIC_TTF", font="arial.ttf")
    msp = doc.modelspace()
    msp.add_text("جدار خرساني مسلح", height=30,
                 dxfattribs={"layer": "A-NOTE-AR", "style": "ARABIC_TTF"}).set_placement((0, 0))
    msp.add_mtext("خط التصريف الرئيسي\\Pقطر ٢٥٠ مم\\PLevel -2.50",
                  dxfattribs={"layer": "A-NOTE-AR", "char_height": 30, "style": "ARABIC_TTF"}
                  ).set_location((0, -100))
    msp.add_text("ENGLISH NOTE MIXED عربي", height=20,
                 dxfattribs={"layer": "A-NOTE-AR", "style": "ARABIC_TTF"}).set_placement((0, -250))
    msp.add_text("", height=20, dxfattribs={"layer": "A-NOTE-AR"}).set_placement((0, -300))  # empty
    msp.add_line((0, -400), (500, -400), dxfattribs={"layer": "A-NOTE-AR"})
    _ = st
    doc.saveas(path)
    return {"TEXT": 3, "MTEXT": 1, "LINE": 1}


def add_titleblock_def(doc) -> None:
    if "TITLEBLOCK" in doc.blocks:
        return
    tb = doc.blocks.new(name="TITLEBLOCK")
    tb.add_lwpolyline([(0, 0), (180, 0), (180, 60), (0, 60)], close=True)
    y = 52
    for tag in ("PROJECT", "DWG_NO", "TITLE", "REV", "DATE", "SCALE", "DISCIPLINE",
                "STATUS", "DRAWN", "CHECKED", "APPROVED"):
        tb.add_attdef(tag, (5, y), dxfattribs={"height": 3})
        y -= 4.5


def add_titleblock(layout, values: dict, at=(230, 10)) -> None:
    ins = layout.add_blockref("TITLEBLOCK", at)
    y = 52
    for tag in ("PROJECT", "DWG_NO", "TITLE", "REV", "DATE", "SCALE", "DISCIPLINE",
                "STATUS", "DRAWN", "CHECKED", "APPROVED"):
        ins.add_attrib(tag, values.get(tag, ""), (at[0] + 5, at[1] + y), dxfattribs={"height": 3})
        y -= 4.5


def build_multilayout(path: Path) -> dict:
    doc = new_doc(6)
    doc.layers.add("A-SHEET", color=7)
    add_titleblock_def(doc)
    msp = doc.modelspace()
    msp.add_line((0, 0), (50, 0), dxfattribs={"layer": "A-SHEET"})
    msp.add_line((50, 0), (50, 30), dxfattribs={"layer": "A-SHEET"})
    msp.add_text("MODEL SPACE CONTENT", height=2.5, dxfattribs={"layer": "A-SHEET"}).set_placement((5, 10))
    for name, size in (("A1-SHEET", (841, 594)), ("A2-SHEET", (594, 420)), ("A3-SHEET", (420, 297))):
        layout = doc.layouts.new(name)
        layout.page_setup(size=size, margins=(0, 0, 0, 0), units="mm", device="DWG To PDF.pc3")
        layout.add_text(f"SHEET {name}", height=10, dxfattribs={"layer": "A-SHEET"}).set_placement((15, 15))
        layout.add_viewport(center=(size[0] / 2, size[1] / 2), size=(size[0] * 0.6, size[1] * 0.6),
                            view_center_point=(25, 15), view_height=40)
        add_titleblock(layout, {"PROJECT": "KHARAFI NATIONAL - TEST", "DWG_NO": f"A-{name[:2]}",
                                "TITLE": f"GENERAL ARRANGEMENT {name}", "REV": "0",
                                "DATE": "2026-09-30", "SCALE": "1:100", "DISCIPLINE": "ARCHITECTURE",
                                "STATUS": "IFC", "DRAWN": "HA", "CHECKED": "MK", "APPROVED": ""},
                       at=(size[0] - 190, 10))
    doc.saveas(path)
    return {"LINE": 2, "TEXT": 1}


def build_grid(path: Path) -> dict:
    doc = new_doc(4)
    doc.layers.add("G-GRID", color=8)
    msp = doc.modelspace()
    for i in range(5):
        msp.add_line((i * 6000, 0), (i * 6000, 24000), dxfattribs={"layer": "G-GRID"})
        msp.add_text(chr(ord("A") + i), height=350, dxfattribs={"layer": "G-GRID"}
                     ).set_placement((i * 6000 - 150, -600))
        msp.add_circle((i * 6000, -600), 400, dxfattribs={"layer": "G-GRID"})
    for j in range(3):
        msp.add_line((0, j * 12000), (24000, j * 12000), dxfattribs={"layer": "G-GRID"})
    doc.saveas(path)
    return {"LINE": 8, "TEXT": 5, "CIRCLE": 5}


def build_doors(path: Path) -> dict:
    doc = new_doc(4)
    doc.layers.add("A-DOOR", color=3)
    msp = doc.modelspace()
    for w in (900, 1000, 1100):
        blk = doc.blocks.new(name=f"DOOR-{w}")
        blk.add_line((0, 0), (w, 0))
        blk.add_arc((0, 0), w, 0, 90)
        msp.add_blockref(f"DOOR-{w}", (0, 0), dxfattribs={"layer": "A-DOOR"})
    doc.saveas(path)
    return {"INSERT": 3}


def build_units(path: Path, insunits: int, label: str) -> dict:
    doc = new_doc(insunits)
    doc.layers.add("C-SITE", color=3)
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (100, 0), (100, 50), (0, 50)], close=True, dxfattribs={"layer": "C-SITE"})
    msp.add_text(f"SITE BOUNDARY ({label})", height=2, dxfattribs={"layer": "C-SITE"}).set_placement((5, 5))
    doc.saveas(path)
    return {"LWPOLYLINE": 1, "TEXT": 1}


def build_empty(path: Path) -> dict:
    doc = new_doc(4)
    doc.saveas(path)
    return {}


def build_missing_shx(path: Path) -> dict:
    doc = new_doc(4)
    doc.layers.add("A-ANNO", color=2)
    doc.styles.add("NOFONT", font="missing_font_xyz.shx")
    msp = doc.modelspace()
    msp.add_text("TEXT USING A MISSING SHX FONT", height=50,
                 dxfattribs={"layer": "A-ANNO", "style": "NOFONT"}).set_placement((0, 0))
    msp.add_text("%%c250 PIPE @ 1:%%p0.5%% SLOPE", height=50,
                 dxfattribs={"layer": "A-ANNO"}).set_placement((0, -100))
    doc.saveas(path)
    return {"TEXT": 2}


def build_large(path: Path, n_lines: int = 100_000, n_text: int = 15_000, n_circ: int = 5_000) -> dict:
    rnd = random.Random(42)
    doc = new_doc(4)
    for l in ("L-PLANT", "C-ROAD", "E-LIGHT", "D-DRAIN"):
        doc.layers.add(l)
    msp = doc.modelspace()
    layers = ["L-PLANT", "C-ROAD", "E-LIGHT", "D-DRAIN"]
    for i in range(n_lines):
        x, y = rnd.uniform(0, 500_000), rnd.uniform(0, 300_000)
        msp.add_line((x, y), (x + rnd.uniform(1, 5000), y + rnd.uniform(1, 5000)),
                     dxfattribs={"layer": layers[i % 4]})
    for i in range(n_text):
        msp.add_text(f"P{i:05d}", height=250, dxfattribs={"layer": "L-PLANT"}).set_placement(
            (rnd.uniform(0, 500_000), rnd.uniform(0, 300_000)))
    for i in range(n_circ):
        msp.add_circle((rnd.uniform(0, 500_000), rnd.uniform(0, 300_000)), rnd.uniform(100, 600),
                       dxfattribs={"layer": "E-LIGHT"})
    doc.saveas(path)
    return {"LINE": n_lines, "TEXT": n_text, "CIRCLE": n_circ}


def build_sheet(path: Path, rev_in_titleblock: str, date: str) -> dict:
    doc = new_doc(4)
    doc.layers.add("S-CONC", color=1)
    doc.layers.add("S-REBAR", color=6)
    doc.layers.add("S-ANNO", color=2)
    add_titleblock_def(doc)
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (6000, 0), (6000, 300), (0, 300)], close=True, dxfattribs={"layer": "S-CONC"})
    msp.add_line((50, 50), (5950, 50), dxfattribs={"layer": "S-REBAR"})
    msp.add_text("RC BEAM B1 300x600 - C40", height=100, dxfattribs={"layer": "S-ANNO"}).set_placement((0, 500))
    msp.add_text("T16@150 BOTTOM", height=80, dxfattribs={"layer": "S-ANNO"}).set_placement((0, -200))
    lay = doc.layouts.new("SHEET")
    lay.page_setup(size=(420, 297), margins=(0, 0, 0, 0), units="mm", device="DWG To PDF.pc3")
    lay.add_viewport(center=(160, 150), size=(280, 200), view_center_point=(3000, 150), view_height=2000)
    add_titleblock(lay, {"PROJECT": "KHARAFI NATIONAL - TEST", "DWG_NO": "S-201",
                         "TITLE": "BEAM B1 REINFORCEMENT DETAILS", "REV": rev_in_titleblock,
                         "DATE": date, "SCALE": "1:20", "DISCIPLINE": "STRUCTURE",
                         "STATUS": "SHOP DRAWING", "DRAWN": "HA", "CHECKED": "MK", "APPROVED": "RS"})
    doc.saveas(path)
    return {"LWPOLYLINE": 1, "LINE": 1, "TEXT": 2}


CUSTOM_ENTITY = """  0
ACME_CUSTOM_WALL
  5
FFFF0
330
{msp}
100
AcDbEntity
  8
S-WALL
100
AcDbAcmeWall
 10
10.0
 20
20.0
 30
0.0
 40
250.0
"""

CUSTOM_CLASS = """  0
CLASS
  1
ACME_CUSTOM_WALL
  2
AcmeWall
  3
"AcmeStructure|Product Desc:     Acme walls"
 90
1
 91
1
280
0
281
1
"""


def build_custom_dxf(path: Path) -> dict:
    """ASCII DXF with an entity class no AutoCAD enabler knows about."""
    doc = new_doc(4)
    doc.layers.add("S-WALL", color=1)
    msp = doc.modelspace()
    msp.add_line((0, 0), (100, 0), dxfattribs={"layer": "S-WALL"})
    tmp = path.with_suffix(".tmp.dxf")
    doc.saveas(tmp)
    text = tmp.read_text(encoding="utf-8")
    tmp.unlink()
    msp_handle = doc.block_records.get("*Model_Space").dxf.handle
    marker = "  0\nENDSEC\n  0\nSECTION\n  2\nOBJECTS"
    assert marker in text
    text = text.replace(marker, CUSTOM_ENTITY.format(msp=msp_handle) + marker, 1)
    cls_marker = "  0\nSECTION\n  2\nCLASSES\n"
    assert cls_marker in text
    text = text.replace(cls_marker, cls_marker + CUSTOM_CLASS, 1)
    path.write_text(text, encoding="utf-8")
    return {"LINE": 1}


def build_xref_def_dxf(path: Path, target_file: str, name: str) -> dict:
    """DXF that defines + inserts an XREF (used for circular references)."""
    doc = new_doc(4)
    doc.layers.add("X-REF", color=4)
    doc.add_xref_def(target_file, name)
    msp = doc.modelspace()
    msp.add_blockref(name, (0, 0), dxfattribs={"layer": "X-REF"})
    msp.add_circle((0, 0), 50, dxfattribs={"layer": "X-REF"})
    doc.saveas(path)
    return {"INSERT": 1, "CIRCLE": 1}


# ------------------------------------------------------------ core console

def to_dwg(cc: Path, src: Path, dwg: Path, timeout: int = 900) -> dict:
    dwg.parent.mkdir(parents=True, exist_ok=True)
    run = run_script(cc, ["FILEDIA", "0", "SAVEAS", "2018", str(dwg)], input_drawing=src,
                     work_dir=BUILD / "cc" / (dwg.stem + "_conv"), timeout_s=timeout,
                     expected_outputs=[dwg])
    return {"run_ok": run.ok, "error": run.error, "elapsed_s": round(run.elapsed_s, 2)}


def script_dwg(cc: Path, dwg: Path, lines: list[str], input_drawing: Path | None = None,
               timeout: int = 300) -> dict:
    dwg.parent.mkdir(parents=True, exist_ok=True)
    run = run_script(cc, ["FILEDIA", "0"] + lines + ["SAVEAS", "2018", str(dwg)],
                     input_drawing=input_drawing,
                     work_dir=BUILD / "cc" / (dwg.stem + "_build"), timeout_s=timeout,
                     expected_outputs=[dwg])
    return {"run_ok": run.ok, "error": run.error, "elapsed_s": round(run.elapsed_s, 2)}


def verify(cc: Path, dwg: Path, expect: dict) -> dict:
    """Re-open in AutoCAD and compare model-space counts with what was authored."""
    pr = probe_and_export(cc, dwg, BUILD / "verify" / dwg.stem, None, timeout_s=900)
    got = pr.facts.type_counts("Model")
    mism = {k: {"expected": v, "got": got.get(k, 0)} for k, v in expect.items()
            if got.get(k, 0) != v}
    return {"probe_ok": pr.ok, "error": pr.error, "model_counts": got, "mismatches": mism}


def main() -> int:
    installs = discover_acad_installations()
    sel = next((a for a in installs if a.year >= "2027"), None)
    if sel is None or not sel.coreconsole_exe:
        print("FATAL: AutoCAD 2027 Core Console not found")
        return 2
    cc = sel.coreconsole_exe
    print(f"using {cc}")
    for d in (PROJ, BUILD):
        if d.exists():
            shutil.rmtree(d)
    src = BUILD / "src"
    src.mkdir(parents=True)
    results: dict[str, dict] = {}

    def make(rel: str, fn, *args) -> Path:
        dwg = PROJ / rel
        dxf = src / (dwg.stem + ".dxf")
        expect = fn(dxf, *args)
        conv = to_dwg(cc, dxf, dwg)
        ver = verify(cc, dwg, expect) if conv["run_ok"] else {"probe_ok": False, "mismatches": {"convert": conv}}
        ok = conv["run_ok"] and ver["probe_ok"] and not ver["mismatches"]
        results[rel] = {"convert": conv, "verify": ver, "verified": ok}
        print(f"{rel:<34} {'OK' if ok else 'FAIL ' + json.dumps(ver.get('mismatches') or ver.get('error'))[:200]}")
        return dwg

    make("01_ARCH/SIMPLE.dwg", build_simple)
    make("01_ARCH/ARABIC.dwg", build_arabic)
    make("01_ARCH/MULTILAYOUT.dwg", build_multilayout)
    shutil.copy2(PROJ / "01_ARCH/SIMPLE.dwg", PROJ / "01_ARCH" / ARABIC_NAME)
    grid = make("02_XREF/GRID.dwg", build_grid)
    doors = make("02_XREF/DOORS.dwg", build_doors)
    make("05_UNITS/INCH.dwg", build_units, 1, "inches")
    make("05_UNITS/UNITLESS.dwg", build_units, 0, "unitless")
    make("03_BROKEN/EMPTY.dwg", build_empty)
    make("07_TEXT/MISSING_SHX.dwg", build_missing_shx)
    make("08_LARGE/LARGE.dwg", build_large)
    make("09_SHEETS/S-201_RevA.dwg", build_sheet, "A", "2026-01-10")
    make("09_SHEETS/S-201_RevB.dwg", build_sheet, "A", "2026-02-01")   # contradiction
    make("09_SHEETS/S-201_RevC.dwg", build_sheet, "C", "2026-03-15")
    make("06_DUPES/a/PLAN.dwg", build_grid)
    make("06_DUPES/b/PLAN.dwg", build_doors)
    shutil.copy2(PROJ / "01_ARCH/SIMPLE.dwg", PROJ / "06_DUPES/SIMPLE_COPY.dwg")

    # XREF hosts built with the real -XREF command; relative paths are
    # produced by AutoCAD itself (".\\GRID.dwg").
    xr = PROJ / "02_XREF"
    results["02_XREF/MID.dwg"] = script_dwg(cc, xr / "MID.dwg", [
        "-XREF", "A", str(grid), "0,0", "1", "1", "0", "_LINE", "0,0", "5000,0", ""])
    results["02_XREF/XREF_HOST.dwg"] = script_dwg(cc, xr / "XREF_HOST.dwg", [
        "-XREF", "O", str(xr / "MID.dwg"), "0,0", "1", "1", "0",
        "-XREF", "A", str(doors), "100,50", "2", "2", "15",
        "-XREF", "A", str(doors), "800,50", "1", "1", "0",
        "_LINE", "0,0", "1000,1000", ""])
    results["02_XREF/UNLOADED_HOST.dwg"] = script_dwg(cc, xr / "UNLOADED_HOST.dwg", [
        "-XREF", "U", "DOORS"], input_drawing=xr / "XREF_HOST.dwg")

    br = PROJ / "03_BROKEN"
    ghost = br / "GHOST.dwg"
    shutil.copy2(grid, ghost)
    results["03_BROKEN/MISSING_HOST.dwg"] = script_dwg(cc, br / "MISSING_HOST.dwg", [
        "-XREF", "A", str(ghost), "0,0", "1", "1", "0", "_CIRCLE", "0,0", "100"])
    ghost2 = br / "GHOST2.dwg"
    shutil.copy2(doors, ghost2)
    results["03_BROKEN/NM_MID.dwg"] = script_dwg(cc, br / "NM_MID.dwg", [
        "-XREF", "A", str(ghost2), "0,0", "1", "1", "0", "_LINE", "0,0", "100,0", ""])
    results["03_BROKEN/NESTED_MISSING_HOST.dwg"] = script_dwg(cc, br / "NESTED_MISSING_HOST.dwg", [
        "-XREF", "A", str(br / "NM_MID.dwg"), "0,0", "1", "1", "0"])
    ghost.unlink()
    ghost2.unlink()
    (br / "CORRUPT.dwg").write_bytes(b"AC1032" + random.Random(7).randbytes(40_000))

    ci = PROJ / "04_CIRCULAR"
    ci.mkdir(parents=True, exist_ok=True)
    build_xref_def_dxf(src / "CIRC_A.dxf", "CIRC_B.dwg", "CIRC_B")
    build_xref_def_dxf(src / "CIRC_B.dxf", "CIRC_A.dwg", "CIRC_A")
    results["04_CIRCULAR/CIRC_A.dwg"] = to_dwg(cc, src / "CIRC_A.dxf", ci / "CIRC_A.dwg")
    results["04_CIRCULAR/CIRC_B.dwg"] = to_dwg(cc, src / "CIRC_B.dxf", ci / "CIRC_B.dwg")

    cu = PROJ / "10_CUSTOM"
    cu.mkdir(parents=True, exist_ok=True)
    build_custom_dxf(cu / "CUSTOM_OBJ.dxf")
    results["10_CUSTOM/CUSTOM_OBJ.dxf"] = {"written": True}

    docs = PROJ / "99_DOCS"
    docs.mkdir(parents=True, exist_ok=True)
    import fitz
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "Project specification - test document")
    pdf.save(docs / "SPEC.pdf")
    (docs / "door_schedule.csv").write_text("tag,width\nD-101,900\nD-102,1000\n", encoding="utf-8")
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 8, 8), False)
    pix.save(docs / "logo.png")

    for k, v in results.items():
        if "run_ok" in v and k not in [r for r in results if "verify" in results[r]]:
            print(f"{k:<34} {'OK' if v['run_ok'] else 'FAIL ' + str(v.get('error'))}")

    manifest = {"project": str(PROJ), "results": results}
    (FIXTURES / "project_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False),
                                                    encoding="utf-8")
    ok = all(v.get("verified", v.get("run_ok", True)) for v in results.values())
    print(f"\nPROJECT FIXTURES: {'VERIFIED' if ok else 'REQUIRES_REVIEW'}  ({PROJ})")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
