---
name: cad-quantity-takeoff
description: >
  Construction quantity takeoff (BoQ) from AutoCAD DWG projects: concrete
  volumes (m³), steel reinforcement (diameter, length, count, weight in
  kg/ton), wood formwork areas (m²), lengths and areas — by converting DWG
  with all XREFs to DXF via the CAD AI Preprocessor, then computing
  quantities from its verified JSON outputs into an Excel BoQ workbook.
  Use whenever the user asks for quantities from drawings, a BoQ, bar
  bending schedule, rebar weight, concrete volume, or formwork area, or to
  "get full data from DWG to DXF and collect lengths, areas, steel,
  formwork, concrete" — even if they don't say "takeoff". Also trigger on
  Arabic phrasings: حصر كميات, حصر أعمال الخرسانة والحديد, كميات الخرسانة,
  حديد التسليح / جدول الحديد, خشب الشدات / الفورم, كميات من المخططات.
---

# CAD Quantity Takeoff (DWG → DXF → Excel BoQ)

Produce a traceable bill of quantities from a folder of DWG drawings.
Everything exact (lengths, areas, counts) comes from a verified preprocessing
pipeline; everything inferred (bar diameter assignment, concrete thickness,
element type) is computed with rules and reported with its evidence on a
separate **Review/Assumptions** sheet. Never present an inference as a fact.

## Pipeline

```
project folder (DWG + XREFs)
  → [1] CAD AI Preprocessor  →  <project>_AI_PROJECT/  (verified DXF + JSON)
  → [2] readiness check      →  verdict READY / REQUIRES REVIEW
  → [3] scripts/takeoff_boq.py  →  BoQ.xlsx
  → [4] review pass          →  present totals + open items to the user
```

## Step 1 — Run the preprocessor

The CAD AI Preprocessor is installed at `C:\ConstructionAI\Skills\cad_ai_preprocessor`
(entry `cli.py`; packaged exe in `dist\CADAIPreprocessor\`). If that path is
missing, search the drive for `cad_ai_preprocessor` / `cadai-cli.exe` before
asking the user.

```bash
cd C:\ConstructionAI\Skills\cad_ai_preprocessor
python cli.py run "<project folder>"        # or: dist\..\cadai-cli.exe run ...
python cli.py selftest                      # first time only → SYSTEM READY
```

- Output lands in `<project>_AI_PROJECT` **next to** the project folder; sources
  are never modified.
- Re-runs reuse verified work (checkpoints keyed by source SHA-256), so re-running
  after changes is cheap.
- Before trusting any number, read the verified Core Console behaviours in
  [references/acad-coreconsole.md](references/acad-coreconsole.md) if you need to
  drive AutoCAD yourself (custom probes, exports, plots).

## Step 2 — Check readiness

Read `<project>_AI_PROJECT/00_MANIFEST/AI_READINESS.json`:

- `READY` → proceed.
- `REQUIRES REVIEW` → proceed **but** list the exact failing reasons to the user
  up front; quantities for failed drawings are excluded, never guessed. Failed
  drawings are isolated — the rest are still usable.

## Step 3 — Compute the BoQ

```bash
python "<skill dir>/scripts/takeoff_boq.py" "<project>_AI_PROJECT" --out BoQ.xlsx
```

The script reads the preprocessor's JSON (see
[references/preprocessor-output-map.md](references/preprocessor-output-map.md))
and applies the takeoff rules in
[references/takeoff-rules.md](references/takeoff-rules.md) — rebar annotation
parsing (`Ø12@200`, `4Ø16`, `T10-150`), weight `kg/m = d²/162`, concrete volume
`area × thickness`, formwork `perimeter × thickness + soffit area`, XREF
de-duplication. Read both references before modifying detection rules or
explaining a number to the user.

Excel sheets produced: **Summary · Concrete · Rebar · Formwork · Blocks ·
Review**. Every row carries `drawing`, `handle`, `layer` for traceability back
to the source entity.

## Step 4 — Review pass (with the user)

Open the workbook and report: concrete m³ total, rebar tonnage by diameter,
formwork m² total, and **the number of Review items** — rows where a diameter,
thickness, or element type could not be determined from the drawing.

What the takeoff can and cannot do — say this plainly when presenting:

- **Exact (proven):** entity lengths, closed areas, block counts, per-layer
  totals — in drawing units, converted to mm/m/m².
- **Rule-based (flagged):** rebar diameter assignment from nearby text
  annotations, thickness from texts like `R.C. WALL t=250`, element type
  guesses for formwork.
- **Not detected:** rebar drawn without any annotation or on unrecognised
  layers (lands on the Review sheet as unclassified steel length), embedded
  objects inside unexploded proxies, quantities only visible in detail
  bubbles/schedules referenced but not present in the drawing set.

Layer and annotation conventions vary by office. If the user's project has its
own rebar/steel/concrete layer names or bar mark style, pass them to the script
(`--rebar-layer-regex`, `--concrete-layer-regex`) or update the defaults at the
top of `scripts/takeoff_boq.py` rather than editing results by hand.

## Honesty rules

- A missing quantity is reported as missing; it is never interpolated or
  "typical value"-filled.
- Any number the user could challenge must be traceable to `drawing + handle`
  or to an explicit assumption row.
- If XREFs are missing/unloaded, say which drawings are affected
  (`06_XREF/missing_xrefs.json`) — their quantities are incomplete.
