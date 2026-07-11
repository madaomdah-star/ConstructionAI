# TODO

## Done — M1: Backend foundation + working pipeline

- [x] Core: config, logging, exceptions, filesystem storage
- [x] Pydantic schema layer: geometry, drawing, reinforcement, BBS, reports, jobs
- [x] PDF parsing (PyMuPDF): text spans, vector lines, scale detection, title block
- [x] OCR fallback (Tesseract, optional/graceful degrade)
- [x] Member detection: beam/column/slab/footing/wall (label + rectangle geometry)
- [x] Reinforcement extraction: bar mark, diameter, spacing, hook, lap, bend shape
- [x] Geometry engine: scale conversion, fragment merging, dedup, consistency checks
- [x] Engineering rules: spacing consistency, cover, bar/lap length, impossible reinforcement
- [x] BBS engine: shape code, cutting length, quantity, unit/total weight
- [x] Reports: quantity takeoff, reinforcement/concrete summary, warnings, missing info, confidence score
- [x] Export: JSON, CSV, Excel, PDF
- [x] Async job manager + pipeline orchestrator
- [x] API: `/upload` `/process/{id}` `/status/{id}` `/results/{id}` `/bbs/{id}` `/download/{id}`
- [x] 65 unit + integration tests (pytest), full API round-trip test

## Next — M2: AI/CV depth

- [ ] Replace label-proximity member detection with real CV-based outline detection (OpenCV contour/line clustering) for non-rectangular and unlabelled members
- [ ] Broaden reinforcement regex/NLP to handle multi-line schedule tables, not just inline callouts
- [ ] Bend/hook/lap recognition from drawing symbols (not just text keywords) — detect hook/bend glyphs near bar leader lines
- [ ] Dimension extraction from dimension-line annotations (not just explicit `L=` callouts)
- [ ] Multi-page cross-referencing (e.g. beam schedule table on one page, plan on another)

## Next — M3: Export & report polish

- [ ] Richer PDF report layout (cover page, per-member breakdown, charts)
- [ ] Concrete summary: formwork area estimate alongside volume
- [ ] Configurable engineering constants (lap factor, bend deduction, hook allowance) via settings instead of module constants

## Next — M4: Frontend (React + TypeScript)

- [ ] Dashboard, Upload, Processing, Drawing Viewer, BBS Viewer, Quantity Reports, Settings pages
- [ ] Live progress polling against `/status/{id}`
- [ ] Drawing viewer with detected member/reinforcement overlay

## Next — M5: Deployment

- [ ] Dockerfile (backend) + Dockerfile (frontend)
- [ ] docker-compose.yml wiring both + volume-mounted storage dirs
- [ ] Linux VPS deployment guide (systemd unit / reverse proxy)
- [ ] Windows local run guide polish (already covered minimally in README)

## Known simplifications (by design, documented in code)

- Bend deduction (2×d per 90°), hook allowance (9×d), tension lap (40×d) are conservative rule-of-thumb constants, not code-specific (BS 8110/EN 1992/ACI 318) values — see `bbs_engine.py` and `engineering_rules.py` docstrings.
- Member cross-section width/depth are derived from a single plan-view bounding box (min dimension used for both), since a 2D rectangle alone can't separate true width from depth without a section view.
- Rectangle-outline reconstruction relies on PDF vector line ordering emitted by `pdf_parser.py`; arbitrary/non-rectangular outlines aren't recovered yet (tracked in M2).
