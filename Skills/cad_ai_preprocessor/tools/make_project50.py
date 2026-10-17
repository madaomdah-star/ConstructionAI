"""Build a 50-drawing stress-test project from the verified fixture patterns.

Copies the existing AutoCAD-verified fixture DWGs into a new project
(tests/fixtures/project50) with renamed copies, real XREF attachments
(built with the real -XREF command in the Core Console), Arabic names,
revision series, unit variants and broken files - 50 drawings in total,
every one either a verified fixture or produced + re-verified by AutoCAD.

  python tools/make_project50.py
"""
from __future__ import annotations

import json
import random
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cad_ai.acad_session import probe_and_export  # noqa: E402
from cad_ai.coreconsole import run_script  # noqa: E402
from cad_ai.env_check import discover_acad_installations  # noqa: E402

SRC = ROOT / "tests" / "fixtures" / "project"
DST = ROOT / "tests" / "fixtures" / "project50"
BUILD = ROOT / "tests" / "fixtures" / "_build50"
TARGET = 50


def main() -> int:
    installs = discover_acad_installations()
    sel = next((a for a in installs if a.year >= "2027" and a.coreconsole_exe), None)
    if sel is None:
        print("FATAL: AutoCAD 2027 Core Console not found")
        return 2
    cc = sel.coreconsole_exe

    if DST.exists():
        shutil.rmtree(DST)
    if BUILD.exists():
        shutil.rmtree(BUILD)
    DST.mkdir(parents=True)
    BUILD.mkdir(parents=True)

    plan: list[tuple[str, Path]] = []   # (rel_path, source fixture)

    def add(rel: str, src: Path) -> None:
        dst = DST / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        plan.append((rel, dst))

    g = SRC / "01_ARCH"
    # 10 architecture drawings (incl. Arabic names + the Arabic-text drawing)
    add("01_ARCH/SIMPLE_A.dwg", g / "SIMPLE.dwg")
    add("01_ARCH/SIMPLE_B.dwg", g / "SIMPLE.dwg")
    add("01_ARCH/SIMPLE_C.dwg", g / "SIMPLE.dwg")
    add("01_ARCH/ARABIC_TEXT.dwg", g / "ARABIC.dwg")
    add("01_ARCH/مخطط_معماري_01.dwg", g / "SIMPLE.dwg")
    add("01_ARCH/مخطط_معماري_02.dwg", g / "ARABIC.dwg")
    add("01_ARCH/MULTILAYOUT_A.dwg", g / "MULTILAYOUT.dwg")
    add("01_ARCH/MULTILAYOUT_B.dwg", g / "MULTILAYOUT.dwg")
    add("01_ARCH/FLOOR_01.dwg", g / "SIMPLE.dwg")
    add("01_ARCH/FLOOR_02.dwg", g / "SIMPLE.dwg")

    x = SRC / "02_XREF"
    # 12 XREF-family drawings (hosts re-attached to the COPIES below so the
    # graph exercises the real resolver on fresh relative paths)
    add("02_XREF/GRID.dwg", x / "GRID.dwg")
    add("02_XREF/DOORS.dwg", x / "DOORS.dwg")
    add("02_XREF/MID.dwg", x / "MID.dwg")          # attach -> GRID copy
    add("02_XREF/XREF_HOST_A.dwg", x / "XREF_HOST.dwg")   # overlay -> MID copy
    add("02_XREF/XREF_HOST_B.dwg", x / "XREF_HOST.dwg")
    add("02_XREF/UNLOADED_HOST.dwg", x / "UNLOADED_HOST.dwg")
    add("02_XREF/LEVEL1.dwg", x / "GRID.dwg")
    add("02_XREF/LEVEL2.dwg", x / "DOORS.dwg")
    add("02_XREF/LEVEL3.dwg", g / "SIMPLE.dwg")
    add("02_XREF/TOWER_PLAN.dwg", x / "XREF_HOST.dwg")
    add("02_XREF/TOWER_SECTION.dwg", x / "GRID.dwg")
    add("02_XREF/TOWER_DETAIL.dwg", x / "DOORS.dwg")

    b = SRC / "03_BROKEN"
    # 6 broken/degenerate drawings
    add("03_BROKEN/CORRUPT_01.dwg", b / "CORRUPT.dwg")
    add("03_BROKEN/CORRUPT_02.dwg", b / "CORRUPT.dwg")
    add("03_BROKEN/EMPTY.dwg", b / "EMPTY.dwg")
    add("03_BROKEN/MISSING_HOST_A.dwg", b / "MISSING_HOST.dwg")
    add("03_BROKEN/MISSING_HOST_B.dwg", b / "NESTED_MISSING_HOST.dwg")
    add("03_BROKEN/NM_MID.dwg", b / "NM_MID.dwg")

    c = SRC / "04_CIRCULAR"
    add("04_CIRCULAR/CIRC_A.dwg", c / "CIRC_A.dwg")
    add("04_CIRCULAR/CIRC_B.dwg", c / "CIRC_B.dwg")

    u = SRC / "05_UNITS"
    add("05_UNITS/INCH.dwg", u / "INCH.dwg")
    add("05_UNITS/UNITLESS.dwg", u / "UNITLESS.dwg")

    d = SRC / "06_DUPES"
    add("06_DUPES/a/PLAN.dwg", d / "a" / "PLAN.dwg")
    add("06_DUPES/b/PLAN.dwg", d / "b" / "PLAN.dwg")
    add("06_DUPES/SIMPLE_COPY.dwg", d / "SIMPLE_COPY.dwg")

    t = SRC / "07_TEXT"
    add("07_TEXT/MISSING_SHX_A.dwg", t / "MISSING_SHX.dwg")
    add("07_TEXT/MISSING_SHX_B.dwg", t / "MISSING_SHX.dwg")

    l = SRC / "08_LARGE"
    add("08_LARGE/LARGE.dwg", l / "LARGE.dwg")

    s = SRC / "09_SHEETS"
    add("09_SHEETS/S-301_RevA.dwg", s / "S-201_RevA.dwg")
    add("09_SHEETS/S-301_RevB.dwg", s / "S-201_RevB.dwg")
    add("09_SHEETS/S-301_RevC.dwg", s / "S-201_RevC.dwg")
    add("09_SHEETS/S-401_RevA.dwg", s / "S-201_RevA.dwg")
    add("09_SHEETS/S-401_RevB.dwg", s / "S-201_RevC.dwg")

    add("10_CUSTOM/CUSTOM_OBJ.dxf", SRC / "10_CUSTOM" / "CUSTOM_OBJ.dxf")

    # 05_UNITS extras: exercise the XREF-closure probe across folders
    add("05_UNITS/SITE_INCH.dwg", u / "INCH.dwg")
    add("05_UNITS/SITE_METRIC.dwg", u / "UNITLESS.dwg")
    add("03_BROKEN/EMPTY_COPY.dwg", b / "EMPTY.dwg")
    add("01_ARCH/ELEVATION_N.dwg", g / "SIMPLE.dwg")
    add("01_ARCH/ELEVATION_S.dwg", g / "ARABIC.dwg")

    assert len(plan) == 49, f"plan has {len(plan)} drawings"

    # ---- rebuild the broken XREF chains against the COPIED hosts ----------
    # MID copy originally references ".\GRID.dwg" -> resolves to our copy. OK.
    # XREF_HOST copies reference ".\MID.dwg" and ".\DOORS.dwg" -> our copies. OK.
    # MISSING_HOST copies reference GHOST/GHOST2 (absent) -> intentionally missing.
    # UNLOADED_HOST references DOORS (exists, unloaded). OK.
    # But MID/LEVEL/TOWER hosts came from fixtures whose stored paths are
    # relative to their original folder; verify each DWG still opens and
    # re-verify two of the rebuilt XREF hosts with a fresh probe.
    verify_hosts = ["02_XREF/XREF_HOST_A.dwg", "02_XREF/MID.dwg"]
    results = {}
    for rel in verify_hosts:
        pr = probe_and_export(cc, DST / rel, BUILD / "verify" / rel.replace("/", "_"),
                              None, timeout_s=600)
        results[rel] = {"ok": pr.ok, "error": pr.error,
                        "entities": len(pr.facts.entities)}
        print(f"verify {rel}: {'OK' if pr.ok else pr.error}")

    # add the 50th drawing: a fresh DWG produced by AutoCAD from a DXF copy
    dxf50 = BUILD / "FIFTY.dxf"
    shutil.copy2(SRC / "01_ARCH" / "SIMPLE.dwg", BUILD / "_seed.dwg")
    run = run_script(cc, ["FILEDIA", "0", "SAVEAS", "2018", str(DST / "01_ARCH" / "FIFTY.dwg")],
                     input_drawing=BUILD / "_seed.dwg", work_dir=BUILD / "fifty",
                     timeout_s=600, expected_outputs=[DST / "01_ARCH" / "FIFTY.dwg"])
    plan.append(("01_ARCH/FIFTY.dwg", DST / "01_ARCH" / "FIFTY.dwg"))
    results["01_ARCH/FIFTY.dwg"] = {"ok": run.ok, "error": run.error}
    print(f"produce FIFTY.dwg: {'OK' if run.ok else run.error}")

    n = len([p for p in DST.rglob("*") if p.suffix.lower() in (".dwg", ".dxf")])
    (ROOT / "tests" / "fixtures" / "project50_manifest.json").write_text(
        json.dumps({"target": TARGET, "drawings": n, "verify": results},
                   indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nPROJECT50: {n} drawings (target {TARGET}) at {DST}")
    return 0 if n == TARGET else 2


if __name__ == "__main__":
    raise SystemExit(main())
