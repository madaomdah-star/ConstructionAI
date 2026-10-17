# SCALE REPORT — 50-drawing batch

Purpose: close the gap "tested on 27 drawings" by running the full pipeline on a
**50-drawing stress fixture**, cold and warm, and recording the measurements,
defects found and operating recommendations. 1,000 drawings is deliberately NOT
tested (per project decision); the extrapolation below is arithmetic, not a claim.

Latest validation: **2026-10-09**, this machine (AutoCAD 2027, accoreconsole 26.0.60,
Windows 11 10.0.26300, Python 3.14.7, `--workers 3`), fixture rebuilt fresh with
`tools/make_fixtures.py` + `tools/make_project50.py` before the run.

## Fixture (`tests/fixtures/project50`, 50 drawings)

Built from the AutoCAD-verified base fixture; every drawing is either a verified
fixture copy or produced by AutoCAD itself. Planted faults, by design:

| Category | Drawings | Planted fault (expected outcome) |
|---|---|---|
| 01_ARCH (14) | copies incl. 2 Arabic file names, multilayouts, elevations, FIFTY | 9x a distant/extreme-coordinate entity (Geometry warning) |
| 02_XREF (12) | nested/overlay/relative-path hosts | 3 MISSING XREFs (GHOST, GHOST2, nested) → INCOMPLETE |
| 03_BROKEN (7) | CORRUPT_01/02 (garbage), EMPTY, EMPTY_COPY, MISSING_HOST_A/B, NM_MID | 2 corrupt → FAILED; 3 missing-XREF hosts |
| 04_CIRCULAR (2) | CIRC_A ↔ CIRC_B | circular XREF; DXFOUT drops the insert (explained warning) |
| 05_UNITS (4) | inch / unitless / site variants | unit evidence tests |
| 06_DUPES (3) | same-name different content + identical copy | duplicate warnings |
| 07_TEXT (2) | missing SHX font | text/font warnings |
| 08_LARGE (1) | ~120k entities | load test |
| 09_SHEETS (5) | revision series with a date contradiction | 8 revision conflicts |
| 10_CUSTOM (1) | unknown ACME custom class | 1 unsupported entity |

So the expected best case is **27 Verified / 18 Warnings / 3 Incomplete / 2 Failed** —
anything else is a pipeline defect.

## Measurements (2026-10-09, workers=3)

| Run | Time | Result |
|---|---|---|
| Cold (fresh output dir) | **2 m 54 s** | 50/50 processed, 27 V / 18 W / 3 I / 2 F, verdict `PROJECT REQUIRES REVIEW` (expected: planted faults) |
| Warm (resume, unchanged sources) | **1 m 18 s** | identical dashboard; `checkpoint_reused: VERIFIED` in per-drawing QA; 48 `dwg_probe` + 46 `pdf` checkpoints reused (corrupt files are never checkpointed) |

Exit code 2 = "PROJECT REQUIRES REVIEW" is correct for this fixture (2 corrupt drawings).
Zero unhandled exceptions, zero internal errors in either run; `source_files_unchanged`
passed (SHA-256 before/after every AutoCAD session); all JSON schema-valid.

Artifacts: 48 DXF, 67 PDFs, 67 PNG previews, 209 JSON files, 120,403 entity rows in
SQLite, 94 checkpoints in `processing.db`.
The only non-VERIFIED acceptance check is `no_failed_drawings` (= the 2 planted
corrupt files). 18 warnings / 3 incomplete / 1 unsupported all map 1:1 to planted
fixture faults (geometry sanity, MISSING XREFs, missing SHX, custom class,
revision-date contradiction).

**Extrapolation (arithmetic only):** 3.49 s/drawing cold, 1.55 s/drawing warm at
`--workers 3` → a 1,000-drawing project ≈ **0.9 h cold / 0.5 h warm**, one Core
Console process per drawing with bounded workers. Still an extrapolation — memory
at that scale is unmeasured (see ENGINEERING_NOTES).

## Defects found and fixed in this session

1. **`cad_ai/lisp/probe.lsp` missing** in the repository copy (only the PyInstaller
   bundle still had it) → every DWG probe failed with `INTERNAL_ERROR
   FileNotFoundError` and the run reported 50/50 failed. Restored from
   `dist/CADAIPreprocessor/_internal/cad_ai/lisp/`.
   Fix: new environment check `probe_lisp` (`cad_ai/env_check.py`) — the AutoCAD
   gate now fails fast with one clear message instead of 50 per-drawing errors.
   Unit test added (`tests/test_unit.py::test_probe_lisp_check`).
2. **Fixture loss**: 4 drawings (CORRUPT_01/02, FLOOR_02, مخطط_معماري_01) missing
   from `project50`, and 6 source DWGs missing from the base fixture — both
   rebuild scripts re-run successfully (`make_fixtures.py`, `make_project50.py`);
   base fixture is 27 files, project50 exactly 50/50 again.
3. Stale/stripped output copies under `tests/_out` were removed and regenerated.

## Operating recommendations

* Keep `cad_ai/lisp/probe.lsp` inside any copy you distribute; the env check now
  catches it at gate 2 with a plain-language message (previously: per-drawing
  INTERNAL_ERROR).
* 1,000 drawings ≈ 1 h cold / 0.5 h warm at 3 workers on this machine; scale
  workers to cores (Core Console is CPU-heavy) and keep the project on a local
  drive (Temp workspace is verified at startup).
* `--no-previews` roughly halves the JSON/PDF stage time on large batches if PNG
  previews are not needed downstream.
* Duplicate repository copies drift; keep one canonical copy (git) and rebuild
  fixtures from `tools/` instead of copying fixture folders around.
