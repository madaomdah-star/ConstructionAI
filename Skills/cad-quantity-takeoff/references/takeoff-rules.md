# Takeoff rules — rebar, concrete, formwork

Detection rules applied by `scripts/takeoff_boq.py`. They encode common
reinforced-concrete drawing conventions (Egyptian/Gulf practice included).
They are **rules, not facts**: each produced quantity is exact only in its
geometry; classification is inference and lands with evidence on the Review
sheet when weak.

## 1. Rebar from annotations

Parse `clean_text` of every text record (English and Arabic drawings use the
same symbol conventions):

| Pattern (regex spirit) | Example | Meaning |
|---|---|---|
| `[ØΦφø⌀]\s?(\d{1,2})\s*(?:@|@@|\-|–)\s*(\d{2,4})` | `Ø12@200` | bar Ø12 mm @ 200 mm spacing |
| `(\d+)\s*[xX×]\s*[ØΦφø⌀]\s?(\d{1,2})` | `4Ø16` | 4 bars Ø16 (counted bars, e.g. in a column) |
| `\b[TY]\s?(\d{1,2})\s*(?:@|\-)?\s*(\d{2,4})?` | `T12@150`, `Y10` | high-tensile bar T/Y = Ø of the number |
| `(\d{1,2})\s?(?:MM\s?)?(?:DIA|DIA\.|DIAMETER)` | `12 DIA` | explicit diameter |
| `t\s?=\s?(\d{2,4})\s*mm?` or `(\d{2,4})\s*mm\s?(THK|THICK|WALL|SLAB)` | `t=250`, `250mm THK` | concrete thickness (also feeds Concrete/Formwork) |

Normalise `Φ φ ø ⌀` → `Ø`. A text that parses as a rebar annotation but has no
geometry within association radius is reported as an annotation without
measured bars (Review).

## 2. Rebar weight

Weight per metre for a plain round bar: `kg/m = d² / 162` (d in mm; the exact
coefficient is 10²/162 ≈ 0.617, i.e. π/4 × 7850 kg/m³ / 1e6). Tonnes = kg/1000.
Do **not** apply an additional lapping/wastage factor in the script — if the
user wants one, add it as a clearly-labelled percentage column downstream.

Bar length = the measured length of the LINE/POLYLINE/ARC entity the
annotation was matched to (exact). Multiplicity:
- explicit count (`4Ø16`) → count × entity length;
- spacing (`Ø12@200`) along a distribution direction → **not** auto-derived in
  v1 (needs the distribution span; requires review) → one measured bar +
  Review note, unless `--derive-spacing-count` is passed, in which case
  count = floor(distribution_length / spacing) using the perpendicular
  dimension of the associated region's bbox.

## 3. Rebar from geometry only

Layers whose name matches `(?i)(rebar|reinforc|reinf|steel|st-)` contribute
all their linear entity lengths per drawing. If a diameter annotation was
matched nearby, the length is billed under that diameter; otherwise it is
summed as **unclassified steel (Ø unknown)** on the Review sheet — never
assumed to be any particular diameter.

## 4. Concrete volume

For every closed boundary (closed polyline / circle with `area`):
- thickness = thickness parsed from the nearest text within association radius
  (`t=…`, `…mm THK`, `WALL t=…`), else `--default-thickness` if given, else
  **none** → area-only Review row (never guess thickness).
- `volume_m3 = area_mm2 × thickness_mm / 1e9`.
- Only closed boundaries on concrete-ish layers count by default
  (`(?i)(^s[-_]|conc|rc\b|r\.c|struct)`) — architecture outlines are
  boundaries, not volume.

## 5. Formwork (wood) area

For each concrete region with a thickness:
- **Side contact** = perimeter × thickness → `perimeter_mm × t_mm / 1e6` m².
- **Soffit** (slab/beam bottom) = enclosed area → `area_mm2 / 1e6` m².
Both are reported as separate columns; the element type (slab / wall /
column / beam) is inferred only from thickness-to-span heuristics and is
always listed as an assumption. Total formwork = sides + soffit of concrete
regions only.

## 6. De-duplication and scope (avoid double counting)

1. Model space only (`space == MODEL`), unless `--all-space`.
2. Skip entities whose `block` is an xref-dependent symbol (from
   `06_XREF/xref_definitions.json`, or names starting `XR|` / `XREF|`) —
   count them from the child drawing instead.
3. A drawing and its exact duplicate (flagged in `00_MANIFEST/revisions.json`
   / discovery) are counted once; duplicates are listed on the Review sheet.
4. Overlapping closed boundaries are **not** de-duplicated (the preprocessor
   does not de-duplicate either) — if two boundaries overlap, the overlap is
   double-counted in area-based quantities; flag drawings whose layers have
   overlapping boundaries for manual review.

## 7. Known limits (say these to the user)

- Rebar detection needs annotations or recognisable layers. Bar marks that
  reference a separate bar-bending schedule table are not expandable unless
  that table is a real CAD table/text in the drawing.
- Wall/slab differentiation is heuristic; the Review sheet exists because a
  wrong element type changes formwork but not concrete volume.
- Quantities are as-modelled, not as-built; no lap lengths, hooks, wastage,
  or cover adjustments unless the user asks and confirms the factors.
