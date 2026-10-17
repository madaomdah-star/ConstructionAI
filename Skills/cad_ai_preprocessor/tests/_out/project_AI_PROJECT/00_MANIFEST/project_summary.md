# Project summary — project

**Verdict: PROJECT REQUIRES REVIEW**  
Overall status: `INCOMPLETE`  
Generated: 2026-10-09T09:26:54.750948+00:00  
Source: `D:\kharafinational\cad_ai_preprocessor\tests\fixtures\project` (read-only)  
Output: `D:\kharafinational\cad_ai_preprocessor\tests\_out\project_AI_PROJECT`

## Overview

- Files discovered/indexed: 30/30
- Drawings processed: 27 (0 added as XREF dependencies)
- File types: csv=1, dwg=26, dxf=1, image=1, pdf=1

## Quality gates

| Gate | Status |
|---|---|
| project_discovery | REQUIRES_REVIEW |
| autocad_environment | VERIFIED |
| xref_resolution | INCOMPLETE |
| dxf_export | INCOMPLETE |
| entity_extraction | INCOMPLETE |
| text_extraction | INCOMPLETE |
| pdf_output | INCOMPLETE |
| json_validation | VERIFIED |
| cross_format_consistency | INCOMPLETE |
| final_ai_package | REQUIRES_REVIEW |

## Disciplines (AI inference — not fact)

- ARCHITECTURE: 6 drawing(s)
- STRUCTURE: 5 drawing(s)
- CIVIL: 2 drawing(s)
- ANNOTATION: 2 drawing(s)
- GRID: 1 drawing(s)
- LANDSCAPE: 1 drawing(s)

## Drawing list

| Drawing | Status | Units | No. | Title | Rev |
|---|---|---|---|---|---|
| 01_ARCH\ARABIC.dwg | VERIFIED | mm | - | - | - |
| 01_ARCH\MULTILAYOUT.dwg | VERIFIED_WITH_WARNINGS | m | A-A1 | GENERAL ARRANGEMENT A1-SHEET | 0 |
| 01_ARCH\SIMPLE.dwg | VERIFIED_WITH_WARNINGS | mm | - | - | - |
| 01_ARCH\مخطط_معماري.dwg | VERIFIED_WITH_WARNINGS | mm | - | - | - |
| 02_XREF\DOORS.dwg | VERIFIED | mm | - | - | - |
| 02_XREF\GRID.dwg | VERIFIED | mm | - | - | - |
| 02_XREF\MID.dwg | VERIFIED | inch | - | - | - |
| 02_XREF\UNLOADED_HOST.dwg | REQUIRES_REVIEW | inch | - | - | - |
| 02_XREF\XREF_HOST.dwg | VERIFIED | inch | - | - | - |
| 03_BROKEN\CORRUPT.dwg | FAILED | - | - | - | - |
| 03_BROKEN\EMPTY.dwg | VERIFIED | mm | - | - | - |
| 03_BROKEN\MISSING_HOST.dwg | INCOMPLETE | inch | - | - | - |
| 03_BROKEN\NESTED_MISSING_HOST.dwg | INCOMPLETE | inch | - | - | - |
| 03_BROKEN\NM_MID.dwg | INCOMPLETE | inch | - | - | - |
| 04_CIRCULAR\CIRC_A.dwg | REQUIRES_REVIEW | mm | - | - | - |
| 04_CIRCULAR\CIRC_B.dwg | REQUIRES_REVIEW | mm | - | - | - |
| 05_UNITS\INCH.dwg | VERIFIED | inch | - | - | - |
| 05_UNITS\UNITLESS.dwg | VERIFIED | unitless | - | - | - |
| 06_DUPES\SIMPLE_COPY.dwg | VERIFIED_WITH_WARNINGS | mm | - | - | - |
| 06_DUPES\a\PLAN.dwg | VERIFIED | mm | - | - | - |
| 06_DUPES\b\PLAN.dwg | VERIFIED | mm | - | - | - |
| 07_TEXT\MISSING_SHX.dwg | REQUIRES_REVIEW | mm | - | - | - |
| 08_LARGE\LARGE.dwg | VERIFIED | mm | - | - | - |
| 09_SHEETS\S-201_RevA.dwg | VERIFIED | mm | S-201 | BEAM B1 REINFORCEMENT DETAILS | A |
| 09_SHEETS\S-201_RevB.dwg | VERIFIED | mm | S-201 | BEAM B1 REINFORCEMENT DETAILS | A |
| 09_SHEETS\S-201_RevC.dwg | VERIFIED | mm | S-201 | BEAM B1 REINFORCEMENT DETAILS | C |
| 10_CUSTOM\CUSTOM_OBJ.dxf | REQUIRES_REVIEW | mm | - | - | - |

## Main drawings (by content size)

- 08_LARGE\LARGE.dwg: 120000 entities, 15000 texts
- 01_ARCH\SIMPLE.dwg: 20 entities, 6 texts
- 01_ARCH\مخطط_معماري.dwg: 20 entities, 6 texts
- 06_DUPES\SIMPLE_COPY.dwg: 20 entities, 6 texts
- 02_XREF\GRID.dwg: 18 entities, 5 texts

## XREF relationships

```
MISSING_HOST.dwg
 └─ GHOST  [MISSING] (attachment, x1) [MISSING]
NESTED_MISSING_HOST.dwg
 └─ NM_MID.dwg (attachment, x1)
     └─ GHOST2  [MISSING] (attachment, x1) [MISSING]
UNLOADED_HOST.dwg
 ├─ DOORS.dwg (attachment, x2) [UNLOADED]
 └─ MID.dwg (overlay, x1)
     └─ GRID.dwg (attachment, x1)
XREF_HOST.dwg
 ├─ DOORS.dwg (attachment, x2)
 └─ MID.dwg (overlay, x1)
     └─ GRID.dwg (attachment, x1)
CIRC_A.dwg
 └─ CIRC_B.dwg (attachment, x1)
     └─ CIRC_A.dwg (attachment, x1)  [CIRCULAR]
```

## Missing references

- `GHOST` in 03_BROKEN\MISSING_HOST.dwg (stored path `.\GHOST.dwg`): MISSING
- `GHOST2` in 03_BROKEN\NESTED_MISSING_HOST.dwg (stored path `.\GHOST2.dwg`): MISSING
- `GHOST2` in 03_BROKEN\NM_MID.dwg (stored path `.\GHOST2.dwg`): MISSING

## Revisions

- **A-A1**: 01_ARCH\MULTILAYOUT.dwg (file rev None, title block rev 0)
  - latest: 01_ARCH\MULTILAYOUT.dwg — title-block revision order, no contradictions
- **S-201**: 09_SHEETS\S-201_RevA.dwg (file rev A, title block rev A), 09_SHEETS\S-201_RevB.dwg (file rev B, title block rev A), 09_SHEETS\S-201_RevC.dwg (file rev C, title block rev C)
  - latest: NOT DETERMINED — not determined: contradictions must be reviewed
  - ⚠ 09_SHEETS\S-201_RevB.dwg: file name says revision B but title block says A
  - ⚠ title-block revision repeated across files: ['A', 'A', 'C']

## Units

- 01_ARCH\ARABIC.dwg: **mm** (confidence 1.0; evidence: INSUNITS=4; MEASUREMENT=1)
- 01_ARCH\MULTILAYOUT.dwg: **m** (confidence 1.0; evidence: INSUNITS=6; MEASUREMENT=1)
- 01_ARCH\SIMPLE.dwg: **mm** (confidence 1.0; evidence: INSUNITS=4; MEASUREMENT=1; 1 dimension(s) display their measured value 1:1 (no DIMLFAC scaling); does not identify the unit)
- 01_ARCH\مخطط_معماري.dwg: **mm** (confidence 1.0; evidence: INSUNITS=4; MEASUREMENT=1; 1 dimension(s) display their measured value 1:1 (no DIMLFAC scaling); does not identify the unit)
- 02_XREF\DOORS.dwg: **mm** (confidence 1.0; evidence: INSUNITS=4; MEASUREMENT=1)
- 02_XREF\GRID.dwg: **mm** (confidence 1.0; evidence: INSUNITS=4; MEASUREMENT=1)
- 02_XREF\MID.dwg: **inch** (confidence 1.0; evidence: INSUNITS=1; MEASUREMENT=0)
- 02_XREF\UNLOADED_HOST.dwg: **inch** (confidence 1.0; evidence: INSUNITS=1; MEASUREMENT=0)
- 02_XREF\XREF_HOST.dwg: **inch** (confidence 1.0; evidence: INSUNITS=1; MEASUREMENT=0)
- 03_BROKEN\EMPTY.dwg: **mm** (confidence 1.0; evidence: INSUNITS=4; MEASUREMENT=1)
- 03_BROKEN\MISSING_HOST.dwg: **inch** (confidence 1.0; evidence: INSUNITS=1; MEASUREMENT=0)
- 03_BROKEN\NESTED_MISSING_HOST.dwg: **inch** (confidence 1.0; evidence: INSUNITS=1; MEASUREMENT=0)
- 03_BROKEN\NM_MID.dwg: **inch** (confidence 1.0; evidence: INSUNITS=1; MEASUREMENT=0)
- 04_CIRCULAR\CIRC_A.dwg: **mm** (confidence 1.0; evidence: INSUNITS=4; MEASUREMENT=1)
- 04_CIRCULAR\CIRC_B.dwg: **mm** (confidence 1.0; evidence: INSUNITS=4; MEASUREMENT=1)
- 05_UNITS\INCH.dwg: **inch** (confidence 1.0; evidence: INSUNITS=1; MEASUREMENT=0)
- 05_UNITS\UNITLESS.dwg: **unitless** (confidence 0.0; evidence: MEASUREMENT=0)
- 06_DUPES\SIMPLE_COPY.dwg: **mm** (confidence 1.0; evidence: INSUNITS=4; MEASUREMENT=1; 1 dimension(s) display their measured value 1:1 (no DIMLFAC scaling); does not identify the unit)
- 06_DUPES\a\PLAN.dwg: **mm** (confidence 1.0; evidence: INSUNITS=4; MEASUREMENT=1)
- 06_DUPES\b\PLAN.dwg: **mm** (confidence 1.0; evidence: INSUNITS=4; MEASUREMENT=1)
- 07_TEXT\MISSING_SHX.dwg: **mm** (confidence 1.0; evidence: INSUNITS=4; MEASUREMENT=1)
- 08_LARGE\LARGE.dwg: **mm** (confidence 1.0; evidence: INSUNITS=4; MEASUREMENT=1)
- 09_SHEETS\S-201_RevA.dwg: **mm** (confidence 1.0; evidence: INSUNITS=4; MEASUREMENT=1)
- 09_SHEETS\S-201_RevB.dwg: **mm** (confidence 1.0; evidence: INSUNITS=4; MEASUREMENT=1)
- 09_SHEETS\S-201_RevC.dwg: **mm** (confidence 1.0; evidence: INSUNITS=4; MEASUREMENT=1)
- 10_CUSTOM\CUSTOM_OBJ.dxf: **mm** (confidence 1.0; evidence: INSUNITS=4; MEASUREMENT=1)

## Processing warnings

- 3 drawing(s) with zero-length geometry
- 3 GEOMETRY_ZERO_AREA_CLOSED
- 3 drawing(s) with self-intersecting outlines
- 3 drawing(s) with entities far from the main area
- 3 model plot(s) where content is tiny on the sheet
- 2 unloaded external reference(s)
- 2 DXF(s) missing a circular XREF attachment
- 2 PDF_SUSPICIOUS_PAGE
- 1 GEOMETRY_DUPLICATE_GEOMETRY
- 1 text style(s) with missing fonts
- 1 unsupported/custom object(s)

## Important uncertainties / blocking issues

- **03_BROKEN\CORRUPT.dwg** (FAILED): AutoCAD could not open or read 03_BROKEN\CORRUPT.dwg (Core Console exit code 53). The file may be corrupt, from an unsupported version, or require an object enabler.
- **03_BROKEN\MISSING_HOST.dwg** (INCOMPLETE): XREF 'GHOST' referenced by 03_BROKEN\MISSING_HOST.dwg cannot be found.
- **03_BROKEN\NESTED_MISSING_HOST.dwg** (INCOMPLETE): XREF 'GHOST2' referenced by 03_BROKEN\NESTED_MISSING_HOST.dwg cannot be found.
- **03_BROKEN\NM_MID.dwg** (INCOMPLETE): XREF 'GHOST2' referenced by 03_BROKEN\NM_MID.dwg cannot be found.
- no_failed_drawings: REQUIRES_REVIEW (expected 0, found 1) 03_BROKEN\CORRUPT.dwg
- drawing 02_XREF\UNLOADED_HOST.dwg is REQUIRES_REVIEW
- drawing 03_BROKEN\MISSING_HOST.dwg is INCOMPLETE
- drawing 03_BROKEN\NESTED_MISSING_HOST.dwg is INCOMPLETE
- drawing 03_BROKEN\NM_MID.dwg is INCOMPLETE
- drawing 04_CIRCULAR\CIRC_A.dwg is REQUIRES_REVIEW
- drawing 04_CIRCULAR\CIRC_B.dwg is REQUIRES_REVIEW
- drawing 07_TEXT\MISSING_SHX.dwg is REQUIRES_REVIEW
- drawing 10_CUSTOM\CUSTOM_OBJ.dxf is REQUIRES_REVIEW

## Output structure

```
00_MANIFEST  project_manifest.json, project_graph.json, project_summary.md, processing_report.html, AI_READINESS.json
01_DXF       AutoCAD-exported ASCII DXF (R2018), one per drawing
02_PDF       AutoCAD-plotted PDFs per layout (+ plot plans in drawing.json)
03_JSON      index.json + <drawing>/drawing.json + chunks/*.json (CAD_FACT / DERIVED_GEOMETRY / AI_INFERENCE)
04_TEXT      texts.json (raw + clean), texts.md, text_quality.json
05_GEOMETRY  quantities.json, sanity.json
06_XREF      xref_graph.json, xref_instances.json, missing_xrefs.json, xref_tree.txt
07_SPATIAL_INDEX  R-tree index per drawing + entity map
08_QA        per-drawing stage reports, fidelity, cross_format.json, sample_validation.json
09_PREVIEWS  PNG previews per layout
10_LOGS      pipeline.log, AutoCAD console logs, processing.db
```
