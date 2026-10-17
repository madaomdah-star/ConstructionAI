# Verified AutoCAD 2027 Core Console behaviours

Empirically verified on this machine (AutoCAD 2027, R26.0.60, Windows 11,
full list in `D:\kharafinational\cad_ai_preprocessor\docs\ENGINEERING_NOTES.md`).
Rely on these when driving `accoreconsole.exe` directly — every one of them
was learned by experiment and several contradict intuition.

## Invocation
- Launch via Python `subprocess` with an argument list, never through
  Git-Bash/MSYS: the shell rewrites `/i` `/s`-style switches into POSIX paths.
- `accoreconsole.exe /i <dwg> /s <script.scr> /readonly` — `/readonly` opens
  without `.dwl/.dwl2` lock files; verify source SHA-256 before and after.
- Give every run a timeout and kill it: a command left waiting for input
  never returns (there is no exit at end of script). One process per drawing.
- Piped stdout is **UTF-16-LE** (NUL bytes between chars) — decode before
  parsing.
- Exit code **53** = cannot open input drawing (corrupt). Exit 0 ≠ success.

## Scripting (.scr / AutoLISP)
- `.scr` must be ASCII — Arabic paths break it. Use `(chr 9)`/`(chr 10)` for
  tab/newline inside inlined LISP; never a `\` escape (breaks the reader);
  write paths with `/`.
- SECURELOAD blocks `(load "x.lsp")` from untrusted folders — **minify and
  inline** LISP into the `.scr`; do not change SECURELOAD/TRUSTEDPATHS.
- `getpropertyvalue`, `dumpallproperties`, `vlax-ename->vla-object` are
  unavailable (no ActiveX in Core Console). Use `entget` / `tblnext` /
  `dictsearch` / `ssget` only.
- `(open f "w" "utf8")` writes exact UTF-8 — have the probe emit a UTF-8 TSV
  file, not console text.
- Layout names come from the `ACAD_LAYOUT` dictionary key
  (`(dictsearch (namedobjdict) "ACAD_LAYOUT")`), not `(assoc 1 layout)` and
  not `(layoutlist)` (undefined).
- `rtos x 2 16` for full precision (`rtos x 2 12` truncates).

## DXF export
- `DXFOUT <file> V 2018 16` → ASCII AC1032, handles preserved.
- `-SAVEAS` is not a Core Console command; use `SAVEAS` with `FILEDIA=0`
  → `2018` + path.

## XREFs (at open, the console prints resolution evidence)
- `Resolve Xref "X": path` / `"X" loaded: path` / `"F.dwg" cannot be found.`
  → parse these lines as AutoCAD's own resolution evidence.
- Unloaded xref: block flags `4` without bit `32`, no `Resolve Xref` line.
- Circular: `Breaking circular reference …`; `DXFOUT` then silently drops
  that xref from the DXF (keep the relationship from the DWG probe).
- Block group 70: 4=xref, 8=overlay, 16=xdep, 32=resolved; dependent symbols
  named `XREF|name`.
- Host↔xref unit conversion is baked into the stored INSERT scale — never
  apply a second conversion.

## Plotting
- `-PLOT` with `DWG To PDF.pc3` works headless; layouts use plot area
  `Layout` with offset `0,0` (the `Center` option aborts the command and the
  rest of the script runs as stray commands).
- Query the plotter media list live with `?`; plot at 1:1 on the layout's
  own paper size.
- Windows has no system PDF printer; this pc3 is the way.
- PDFs from AutoCAD carry text as vectors (nothing extractable) — the JSON
  text layer is the text source; PDF is visual evidence only.
