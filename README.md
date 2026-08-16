# ConstructionAI

AI structural drawing analysis and construction quantity platform. Reads structural PDF drawings, extracts reinforcement the way a structural engineer would read it (not raw OCR), validates it against detailing rules, and produces a fabrication-ready BBS **plus** wood & steel formwork design and takeoff, a priced Bill of Quantities, interim payment certificates, and 3D drawings — with exports and reports.

## Engineering engines

| Engine | Module | Output |
|---|---|---|
| Reinforcement / BBS | `services/bbs_engine.py` | Bar Bending Schedule (shape code, cutting length, weight) |
| Wood formwork | `formwork/wood_engine.py` | Plywood sheets, H20 timber, props + ACI 347 design checks |
| Steel formwork | `formwork/steel_engine.py` | Walers, soldiers, tie rods, wing nuts, scaffolding + rental takeoff |
| BOQ | `boq/engine.py` | Priced bill of quantities (concrete, steel, formwork) |
| IPC / Payments | `boq/ipc_engine.py` | Interim payment certificate with retention, variations, net payable |
| 3D drawings | `drawings/` | Isometric SVG/HTML + glTF 2.0 (rebar / formwork / combined) |
| Reports | `reports/engine.py` | Multi-sheet Excel + PDF deliverables |

## Status

**Milestone 1 (M1) complete**: a working end-to-end backend pipeline — PDF in, validated BBS + reports out — with a full FastAPI surface, exports, and a 65-test suite. See [TODO.md](TODO.md) for what's next (deeper AI/CV detection, PDF export polish, frontend, deployment).

## Architecture

```
backend/app/
  core/            settings, logging, exceptions, filesystem storage
  schemas/         Pydantic models — geometry, drawing, reinforcement, BBS, reports, jobs
  services/
    pdf_parser.py            PyMuPDF text/vector/scale/title-block extraction + OCR fallback
    ocr_engine.py             Tesseract OCR fallback (optional, degrades gracefully if absent)
    member_detector.py        beam/column/slab/footing/wall detection (label + rectangle geometry)
    reinforcement_extractor.py bar-callout parsing (grade/diameter/count/spacing/hook/lap/bend)
    geometry_engine.py        scale conversion, fragment merging, dedup, consistency checks
    engineering_rules.py      spacing/cover/length/lap validation, impossible-reinforcement checks
    bbs_engine.py              shape code, cutting length, quantity, weight -> BBS rows
    report_engine.py          quantity takeoff, summaries, warnings, missing info, confidence
    export_service.py         JSON / CSV / Excel / PDF writers
    job_manager.py            async job state, persisted to cache/jobs/*.json
    pipeline.py                orchestrates the full chain per job
  api/
    routes.py        /upload /process/{id} /status/{id} /results/{id} /bbs/{id} /download/{id}
    deps.py           shared FastAPI dependencies
  main.py             app factory, CORS, exception handlers, startup storage init
tests/                65 unit + integration tests (pytest)
```

Runtime storage lives under `uploads/`, `outputs/`, `cache/`, `models/`, `logs/` at the repo root (git-ignored, created automatically on startup).

## How the analysis pipeline works

1. **Parse** — PyMuPDF extracts vector text spans, line geometry, and a scale annotation (`1:100` etc.) from the PDF. Falls back to OCR (if enabled and Tesseract is installed) when a page has too little vector text.
2. **Detect members** — matches drawing tags (`B1`, `C2`, `F3`, `S1`, `W1`) to reconstructed rectangular outlines to recover each member's footprint.
3. **Extract reinforcement** — parses bar-schedule notation (`5T16-200`, `T12@150`, `3-T20 LAP HOOK`) into structured specs, linked to the nearest member.
4. **Geometry engine** — converts drawing units to real millimetres via the detected scale, merges text fragments split across PDF spans, removes duplicate detections, and flags geometric inconsistencies.
5. **Engineering rules** — validates spacing consistency, cover clearance, bar/lap length sanity, and physically impossible reinforcement (documented, conservative constants — see `engineering_rules.py` / `bbs_engine.py` docstrings).
6. **BBS engine** — computes shape code, cutting length (with bend/hook/lap allowances), quantity, and weight (`d²/162` kg/m) per bar group. Specs that can't be fully resolved are reported as missing information rather than guessed.
7. **Reports** — quantity takeoff, reinforcement summary, concrete summary (where dimensions are known), warnings, missing information, and an aggregate confidence score.

## Running locally (Windows)

```powershell
# from repo root, using the existing .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload
```

API docs: http://127.0.0.1:8000/docs · Health check: http://127.0.0.1:8000/health

Configuration is via environment variables — copy `.env.example` to `.env` and adjust as needed (all values have safe defaults).

## API

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/upload` | Upload a PDF drawing, creates a job |
| POST | `/api/process/{job_id}` | Kick off async analysis |
| GET | `/api/status/{job_id}` | Poll job progress/stage |
| GET | `/api/results/{job_id}` | Members, reinforcement specs, full report |
| GET | `/api/bbs/{job_id}` | The generated Bar Bending Schedule |
| GET | `/api/formwork/{job_id}` | Wood + steel formwork takeoff & design |
| GET | `/api/boq/{job_id}` | Priced bill of quantities |
| GET | `/api/reports/{job_id}` | All engineering outputs in one response |
| GET | `/api/3d/{job_id}?subject=rebar\|formwork\|combined` | Isometric 3D drawing (HTML) |
| GET | `/api/3d/{job_id}/gltf?subject=...` | glTF 2.0 model |
| GET | `/api/download/{job_id}?format=json\|csv\|excel\|pdf` | Export the BBS |
| GET | `/api/download/{job_id}/formwork` | Formwork takeoff (Excel) |
| GET | `/api/download/{job_id}/boq?format=excel\|pdf` | BOQ export |
| POST | `/api/ipc/{job_id}` | Generate interim payment certificate (PDF) |

## Tests

```powershell
.venv\Scripts\python.exe -m pytest
```

65 tests covering every service in isolation plus a full upload → process → results → BBS → download API round trip.

## Deployment

Docker / Docker Compose / Linux VPS instructions are planned for a later milestone — see [TODO.md](TODO.md).
