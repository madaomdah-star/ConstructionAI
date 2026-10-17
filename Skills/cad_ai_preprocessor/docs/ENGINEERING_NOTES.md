# Engineering notes — verified AutoCAD 2027 behaviour

Everything below was established by experiment on this machine
(AutoCAD 2027, R26.0.60, `accoreconsole.exe` 26.0.60, Windows 11 10.0.26300)
and is relied on by the code. If AutoCAD is updated, re-run `cli.py selftest`
and `pytest`; they exercise each point.

## Core Console invocation
| Fact | Consequence in code |
|---|---|
| Git-Bash/MSYS rewrites `/i` `/s` into POSIX paths | always launched via Python `subprocess` with an argument list |
| `/readonly` opens the DWG without creating `.dwl/.dwl2` lock files (directory watched at 20 ms during the session) and the SHA-256 is unchanged | sources are probed **in place, read-only**; the hash is verified before and after every session |
| A command left waiting for input never returns (no exit at end of script) | every run has a timeout and is killed; one process per drawing |
| Console output is UTF-16-LE | `coreconsole._decode_console` |
| Exit code 53 for a non-DWG/corrupt file | reported as `DWG_PROBE_FAILED` with a plain-language message |

## AutoLISP inside the Core Console
| Fact | Consequence |
|---|---|
| `(load "x.lsp")` from an untrusted folder → "File load canceled" (SECURELOAD) | the probe is minified and inlined into the `.scr`; SECURELOAD/TRUSTEDPATHS are **not** changed |
| A `\` escape inside an inlined string breaks the script reader | `minify_lisp` rejects backslashes; code uses `(chr 9)`/`(chr 10)`, paths use `/` |
| `(open f "w" "utf8")` writes exact UTF-8 (Arabic verified byte-for-byte) | probe output is a UTF-8 TSV file, not console text |
| `getpropertyvalue`, `dumpallproperties`, `vlax-ename->vla-object` are unavailable | only `entget` / `tblnext` / `dictsearch` / `ssget` are used |
| `(assoc 1 layout)` returns the PLOTSETTINGS page-setup name, not the layout name | layout names come from the `ACAD_LAYOUT` dictionary key |
| An empty block's `-2` entity can be its `ENDBLK` | excluded from block entity counts |
| `rtos x 2 12` truncates (0.03937007874) | `rtos x 2 16` |

## XREFs
| Fact | Consequence |
|---|---|
| At open the console prints `Resolve Xref "X": path`, `"X" loaded: path`, `"F.dwg" cannot be found.` | parsed as AutoCAD's own resolution evidence and cross-checked with the independent resolver |
| Unloaded XREF: block flags `4` without bit `32`, and **no** `Resolve Xref` line | status `UNLOADED` |
| Missing XREF: `Resolve Xref` + `cannot be found` | status `MISSING` |
| Circular XREF: `Breaking circular reference from "B" to "current drawing"`; AutoCAD then sets flag 16 on the block | dependent symbols are identified by `XREF\|NAME`, not flag 16; cycles detected in the graph |
| `DXFOUT` omits an XREF that AutoCAD broke as circular (insert and block missing from DXF) | explained fidelity difference + `DXF_CIRCULAR_XREF_DROPPED` warning; relationship kept from the DWG probe |
| With XREFs loaded the in-memory DWG holds xref geometry and `XR\|NAME` blocks; DXF stores only an empty xref block + path | explained difference; loaded content count cross-checked against the child drawing |
| Unit conversion host↔XREF is baked into the stored insert scale (DOORS mm at user scale 2 in an inch host → `sx = 2/25.4`) | transforms use the stored scale; `implied_user_scale` is reported, never applied twice |
| Paths written by `-XREF` are relative (`.\GRID.dwg`) | resolver: stored absolute → relative to host → host folder → unique project file name (ambiguity is never guessed) |

## DXF export
`DXFOUT <file> V 2018 16` produces ASCII AC1032 with handles preserved; fidelity is
checked handle-by-handle against the probe (types, layers, layouts, text, attributes,
blocks, extents, INSUNITS).

## Plotting (`-PLOT`, `DWG To PDF.pc3`)
| Fact | Consequence |
|---|---|
| Model prompts end with "shade plot setting"; layout prompts with "scale lineweights / paper space first / hide paperspace" | `PlotPlan.script` |
| With plot area `Layout` the offset prompt has **no** `Center` option; answering `C` aborts the command and the rest of the script runs as commands | layouts use `0,0`; console is scanned for rejected input and all plots are redone in isolated sessions if any is found |
| The plotter's media list is queried live with `?` (112 sizes) | layouts plotted at 1:1 on the media matching their own paper size; substitutions are warned, never silent |
| A distant entity makes "Extents" plots unreadable (content 0.04 % of sheet) | `CONTENT_TOO_SMALL_ON_SHEET` + an extra window plot of the robust content core |
| PDFs contain text as vectors (no extractable PDF text) | the JSON text layer is the text source; PDF is visual evidence only |
| Thin ACI-2 (yellow) lines vanish in greyscale at low DPI | ink is measured in RGB at 72 dpi; "nearly blank" also requires < 5 drawn objects |

## Python libraries
* `rtree` bulk loading rejects an empty stream → empty index built without a stream.
* SQLite connections are thread-bound → all DB access on the main thread; workers read pre-computed checkpoint sets.
* Polyline length/area by flattening is off by ~2.6e-4 for bulge arcs → exact closed forms (`extract.bulge_metrics`).

## Not yet verified
* A real **proxy object** from an AEC/Civil 3D drawing (only a custom DXF class `ACME_CUSTOM_WALL`, which AutoCAD preserved through DWG→DXF, was tested; it is reported as `UNSUPPORTED_OBJECT`).
* `ACAD_TABLE` text extraction and `MULTILEADER` text on real drawings (code paths exist, no fixture).
* **1,000-drawing** runs: measured 100 drawings in 312 s (3 workers, peak 403 MB for all Core Console processes); 1,000 is an extrapolation.
* Missing **SHX bigfonts** for Asian text; Arabic stored as presentation forms in a real legacy drawing (detected in unit tests only).
