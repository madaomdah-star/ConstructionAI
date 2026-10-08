# CAD AI Preprocessor output map (`<project>_AI_PROJECT/`)

Where every piece of takeoff input lives. All paths relative to the
`_AI_PROJECT` root. JSON is UTF-8; per-drawing folder names are
`<discipline>__<drawing name>` (Arabic names preserved). Always resolve
drawing → folder via `03_JSON/index.json` rather than reconstructing names.

| Data | File | Notes |
|---|---|---|
| Drawing index | `00_MANIFEST/…`, `03_JSON/index.json` | `drawings[]`: `drawing_id`, `drawing` (rel path), `status` (VERIFIED / FAILED / …), `units`, `discipline_inference`, paths to `drawing_json` and `texts` |
| Overall verdict | `00_MANIFEST/AI_READINESS.json` | `READY` / `REQUIRES REVIEW` + reasons |
| Entities | `03_JSON/<dir>/chunks/*.json` | `Chunk.entities[]`: `cad_fact{type, layer, layout, space, block, geometry}`, `derived_geometry{length, area, radius, bbox}`, `support`, `source{drawing_id, handle, layer, layout, block}` |
| Texts | `04_TEXT/<dir>/texts.json` | `texts[]`: `raw_text`, `clean_text`, `insert [x,y,z]`, `entity_type`, `source.handle/layer`, `issues` |
| Per-layer totals | `05_GEOMETRY/<dir>/quantities.json` | `primitive_quantities.<layer>.counts / total_length / closed_area` (drawing units); cross-check against the takeoff sum |
| Sanity flags | `05_GEOMETRY/<dir>/sanity.json` | zero-length, degenerate, suspicious entities |
| XREF graph | `06_XREF/xref_graph.json`, `xref_definitions.json`, `missing_xrefs.json`, `xref_instances.json` | which drawings own which xref content; missing/unloaded refs |
| Spatial index | `07_SPATIAL_INDEX/<dir>/` | R-tree; `cad_ai.spatial.SpatialIndex` API (in_bbox, blocks_in_area, text_nearest_entity) |
| Logs / state | `10_LOGS/processing.db`, `pipeline.log` | stage-by-stage provenance |

## Field conventions that matter for takeoff

- Units: `units` is per drawing (typically `mm`). Lengths in
  `derived_geometry.length` and areas in `closed_area` are in drawing units
  (mm² for areas). Convert once, at output: m = mm/1000, m² = mm²/1e6,
  m³ = mm³/1e9.
- A **closed polyline's `length` is its perimeter** — that is what makes
  formwork (perimeter × thickness) computable from the same record that gives
  the area.
- `cad_fact.space` is `MODEL`, `PAPER`, or `BLOCK`. Model space is the takeoff
  scope; paper-space copies of the same geometry are presentation duplicates.
- XREF content: an entity whose `cad_fact.block` is an xref-dependent symbol
  (see `xref_definitions.json`, names may appear as `XR|NAME` / `XREF|NAME`)
  is owned by the child drawing. Count it from the child only, or it is
  double-counted once in the host and once in the xref source.
- `source.handle` is the stable identifier of the entity inside its DWG — the
  join key back to the DXF and PDF evidence.
