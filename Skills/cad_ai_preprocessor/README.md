# CAD AI PREPROCESSOR

Turns a CAD project folder into a **verified, traceable, AI-readable dataset** —
and proves each step worked. Windows + AutoCAD 2027.

```
SELECT PROJECT  →  ANALYZE & PREPARE FOR AI  →  10 quality gates  →  PROJECT READY FOR AI
                                                                     or PROJECT REQUIRES REVIEW (+ exact reasons)
```

## Use it

| | |
|---|---|
| GUI | `dist\CADAIPreprocessor\CADAIPreprocessor.exe` (or `python cli.py gui`) |
| Command line | `dist\CADAIPreprocessor\cadai-cli.exe run <project folder> [--files a.dwg b.dwg] [--workers 2] [--out DIR]` |
| Self test | `cadai-cli.exe selftest` → `SYSTEM STATUS: READY` |

Output goes to `<project>_AI_PROJECT` next to the project (never inside it).
**Source files are never modified**: AutoCAD opens them `/readonly`, and their
SHA-256 is checked before and after every AutoCAD session.

Re-running on the same project reuses verified, unchanged work (checkpoints keyed
by source SHA-256 + pipeline version). **RETRY FAILED** in the GUI does exactly this.

## How it works

| Gate | What is proven |
|---|---|
| 1 Discovery | every file on disk is indexed (re-enumerated to confirm), SHA-256, duplicates, same-name/different-content |
| 2 AutoCAD | AutoCAD 2027 found from the registry, executables run, a real DXF export and a real PDF plot are produced and validated |
| 3 XREF | each reference resolved independently **and** cross-checked with AutoCAD's own resolution; missing / unloaded / overlay / nested / circular / duplicate; per-instance and composed world matrices |
| 4 DXF | AutoCAD exports ASCII DXF R2018; compared to the DWG **handle by handle** (types, layers, layouts, texts, attributes, blocks, units, extents); differences are either explained or flagged |
| 5 Geometry | every entity extracted (CAD_FACT / DERIVED_GEOMETRY), exact lengths/areas, sanity flags, unsupported objects recorded |
| 6 Text | RAW and CLEAN values, Arabic/English, garbling/missing-font detection, text_quality_score |
| 7 PDF | AutoCAD plots each layout at 1:1 on its own paper size; every PDF opened, sized and checked for blank/unreadable pages; PNG previews |
| 8 JSON | every JSON file re-read from disk and validated (Pydantic) + cross-file references |
| 9 Cross-format | DWG = DXF = JSON (entities, layouts, layers, texts, blocks) and every layout accounted for in PDF; deep checks on six auto-selected sample drawings |
| 10 Final acceptance | the full audit checklist; verdict with exact reasons |

The AutoCAD-side reader is an AutoLISP probe run in the Core Console (no .NET SDK
is installed; see `docs/ENGINEERING_NOTES.md` for the verified Core Console behaviour
this relies on).

## Output (`<project>_AI_PROJECT/`)

```
00_MANIFEST   project_manifest.json  project_graph.json  project_summary.md
              processing_report.html AI_READINESS.json   revisions.json  final_acceptance.json
01_DXF        AutoCAD-exported ASCII DXF per drawing
02_PDF        plotted PDFs per layout
03_JSON       index.json, <drawing>/drawing.json, <drawing>/chunks/*.json (≤5000 entities each)
04_TEXT       texts.json (raw+clean+issues), texts.md, text_quality.json
05_GEOMETRY   quantities.json (method/units/sources), sanity.json
06_XREF       xref_graph.json  xref_definitions.json  xref_instances.json  missing_xrefs.json  xref_tree.txt
07_SPATIAL_INDEX  R-tree per drawing (+ cad_ai.spatial query API)
08_QA         per-drawing stage reports, cross_format.json, sample_validation.json, json_validation.json
09_PREVIEWS   PNG per layout
10_LOGS       pipeline.log, AutoCAD console logs, processing.db (SQLite state)
```

Every entity and text carries `source = {drawing_id, drawing, handle, layer, layout, block}`.
AI inferences (discipline, title-block fallbacks) are marked `AI_INFERENCE` with evidence
and a confidence defined as an explicit ratio; they are never stored as facts.

## Spatial queries
```python
from pathlib import Path
from cad_ai.spatial import SpatialIndex
idx = SpatialIndex.load(Path("…_AI_PROJECT/07_SPATIAL_INDEX/01_ARCH__SIMPLE"))
idx.in_bbox(0, 0, 1000, 500)            # entities in an area
idx.blocks_in_area(0, 0, 1000, 500)     # INSERTs in an area
idx.text_nearest_entity("2A")           # nearest text to an entity
idx.dimensions_near("2A", margin=200)   # dimensions near geometry
```

## Scale

Validated on 50 real drawings (`tools/make_project50.py`): 50/50 processed,
zero unhandled exceptions, sources unmodified, and every reported failure is
one of the faults planted in the fixture set.  Cold run 2 m 39 s, warm/resume
1 m 24 s at `--workers 3`; a 1000-drawing project extrapolates to roughly
0.9 h cold and 0.5 h warm.  See `docs/SCALE_50_REPORT.md` for the measurements,
the defects found and the operating recommendations.

## Development
```
pip install -r requirements.txt
python tools/make_fixtures.py          # builds the real-DWG test project with AutoCAD
python tools/make_project50.py         # builds the 50-drawing scale-test project
python -m pytest tests                 # 46 offline + 20 AutoCAD integration tests
python -m PyInstaller packaging/cad_ai_preprocessor.spec --noconfirm
```
