"""AutoCAD Core Console sessions: authoritative DWG probe + ASCII DXF export.

One Core Console process per drawing (isolation: a corrupt drawing can only
kill its own process).  The source DWG is opened with ``/readonly``; the
caller verifies the source SHA-256 before and after every session, so the
"never modify originals" rule is proven, not assumed.

Verified on AutoCAD 2027 (see docs/ENGINEERING_NOTES.md):
  * /readonly creates no .dwl/.dwl2 lock files next to the source;
  * AutoLISP must be inlined in the .scr (SECURELOAD blocks (load ...));
  * the console prints XREF resolution at open:  Resolve Xref "X": path /
    "X" loaded: path / "file.dwg" cannot be found.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .coreconsole import CoreConsoleRun, run_script

LISP_DIR = Path(__file__).with_name("lisp")
PROBE_VERSION = "1"


# ------------------------------------------------------------ lisp inlining

def minify_lisp(source: str) -> list[str]:
    """Split AutoLISP source into top-level forms, one per output line.

    Comments (';' outside strings) are removed and whitespace collapsed.
    Raises ValueError on unbalanced parentheses or backslashes in code
    (they corrupt the script reader - verified on AutoCAD 2027).
    """
    forms: list[str] = []
    buf: list[str] = []
    depth = 0
    in_str = False
    i = 0
    n = len(source)
    while i < n:
        ch = source[i]
        if in_str:
            if ch == "\\":
                raise ValueError("backslash escape inside inlined LISP string")
            buf.append(ch)
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == ";":
            while i < n and source[i] != "\n":
                i += 1
            continue
        if ch == '"':
            in_str = True
            buf.append(ch)
        elif ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            depth -= 1
            if depth < 0:
                raise ValueError("unbalanced ')' in LISP source")
            buf.append(ch)
            if depth == 0:
                form = re.sub(r"\s+", " ", "".join(buf)).strip()
                forms.append(form)
                buf = []
        elif ch.isspace():
            if depth > 0:
                buf.append(" ")
        else:
            if depth == 0:
                raise ValueError(f"atom outside a form at offset {i}: {ch!r}")
            buf.append(ch)
        i += 1
    if depth != 0 or in_str:
        raise ValueError("unbalanced LISP source (unclosed form or string)")
    return forms


def lisp_string(path: Path | str) -> str:
    """Quote a filesystem path for LISP, using forward slashes (no escapes)."""
    s = str(path).replace("\\", "/")
    if '"' in s:
        raise ValueError(f"path contains a double quote: {s}")
    return f'"{s}"'


def _script_safe(path: Path | str) -> str:
    """Scripts are written as strict ASCII.

    Output paths placed in a script must therefore be ASCII; the pipeline
    keeps all AutoCAD work dirs ASCII and moves results afterwards.  Input
    drawings are passed via ``/i`` (Unicode-safe) and never appear here.
    """
    s = str(path)
    try:
        s.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError(f"non-ASCII path cannot be placed in a script: {s}") from exc
    return s


def probe_script_lines(out_tsv: Path, dxf_out: Path | None,
                       dxf_version: str = "2018", precision: int = 16) -> list[str]:
    forms = minify_lisp((LISP_DIR / "probe.lsp").read_text(encoding="utf-8"))
    lines = ["FILEDIA", "0", "CMDDIA", "0"]
    lines += forms
    lines.append(f"(cadai:run {lisp_string(_script_safe(out_tsv))})")
    if dxf_out is not None:
        # DXFOUT <file> V <version> <precision>  (verified prompt sequence)
        lines += ["DXFOUT", _script_safe(dxf_out), "V", dxf_version, str(precision)]
    lines.append('(princ "@@SESSION_END")')
    return lines


# ------------------------------------------------------------ parsing

def _f(s: str, default: float | None = None) -> float | None:
    try:
        return float(s)
    except (TypeError, ValueError):
        return default


def _i(s: str, default: int | None = None) -> int | None:
    try:
        return int(s)
    except (TypeError, ValueError):
        return default


def _pt(s: str) -> tuple[float, float, float] | None:
    if not s:
        return None
    parts = s.split(",")
    try:
        vals = [float(p) for p in parts]
    except ValueError:
        return None
    while len(vals) < 3:
        vals.append(0.0)
    return (vals[0], vals[1], vals[2])


@dataclass
class DwgFacts:
    """What AutoCAD itself reports about a DWG (authoritative side)."""
    header: dict[str, str] = field(default_factory=dict)
    layers: list[dict] = field(default_factory=list)
    styles: list[dict] = field(default_factory=list)
    linetypes: list[str] = field(default_factory=list)
    blocks: list[dict] = field(default_factory=list)
    layouts: list[dict] = field(default_factory=list)
    entities: list[dict] = field(default_factory=list)      # handle,type,layout,layer
    texts: dict[str, dict] = field(default_factory=dict)    # handle -> {type,text}
    attribs: list[dict] = field(default_factory=list)
    inserts: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    end_count: int | None = None
    began: bool = False
    unparsed_lines: int = 0

    @property
    def complete(self) -> bool:
        return self.began and self.end_count is not None and not self.errors

    def xref_blocks(self) -> list[dict]:
        return [b for b in self.blocks if b["is_xref"]]

    def type_counts(self, layout: str | None = None) -> dict[str, int]:
        out: dict[str, int] = {}
        for e in self.entities:
            if layout is None or e["layout"] == layout:
                out[e["type"]] = out.get(e["type"], 0) + 1
        return out

    def to_dict(self) -> dict:
        return {
            "header": self.header, "layers": self.layers, "styles": self.styles,
            "linetypes": self.linetypes, "blocks": self.blocks,
            "layouts": self.layouts, "entity_count": len(self.entities),
            "type_counts": self.type_counts(),
            "text_count": len(self.texts), "attrib_count": len(self.attribs),
            "inserts": self.inserts, "errors": self.errors,
            "end_count": self.end_count, "complete": self.complete,
        }


# BLOCK table flag bits (DXF reference, group 70)
BLK_ANONYMOUS = 1
BLK_HAS_ATTDEFS = 2
BLK_XREF = 4
BLK_OVERLAY = 8
BLK_XDEP = 16
BLK_RESOLVED = 32


def parse_probe_tsv(path: Path) -> DwgFacts:
    facts = DwgFacts()
    if not path.is_file():
        facts.errors.append(f"probe output missing: {path}")
        return facts
    raw = path.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    if "�" in text:
        facts.errors.append("probe output contained invalid UTF-8 sequences")
    for line in text.splitlines():
        if not line:
            continue
        f = line.split("\t")
        kind = f[0]
        try:
            if kind == "BEGIN":
                facts.began = True
            elif kind == "H":
                facts.header[f[1]] = f[2] if len(f) > 2 else ""
            elif kind == "LAYER":
                color = _i(f[2], 7)
                flags = _i(f[5], 0) or 0
                facts.layers.append({
                    "name": f[1], "color": abs(color) if color is not None else None,
                    "is_off": color is not None and color < 0,
                    "linetype": f[3], "lineweight": _i(f[4]),
                    "is_frozen": bool(flags & 1), "is_locked": bool(flags & 4),
                    "flags": flags, "plot": f[6] != "0", "handle": f[7],
                    "true_color": _i(f[8]) if len(f) > 8 else None,
                })
            elif kind == "STYLE":
                facts.styles.append({
                    "name": f[1], "font": f[2], "bigfont": f[3],
                    "flags": _i(f[4], 0), "height": _f(f[5]), "handle": f[6],
                })
            elif kind == "LTYPE":
                facts.linetypes.append(f[1])
            elif kind == "BLOCK":
                flags = _i(f[2], 0) or 0
                hist = {}
                if f[6]:
                    for kv in f[6].split(";"):
                        k, _, v = kv.partition("=")
                        hist[k] = int(v)
                facts.blocks.append({
                    "name": f[1], "flags": flags, "xref_path": f[3],
                    "base_point": _pt(f[4]), "entity_count": _i(f[5], 0),
                    "type_counts": hist, "handle": f[7] if len(f) > 7 else "",
                    "is_xref": bool(flags & BLK_XREF),
                    "is_overlay": bool(flags & BLK_OVERLAY),
                    # dependent symbols are named "XREF|NAME"; flag 16 alone is not
                    # reliable (AutoCAD sets it on an xref it broke as circular)
                    "is_xref_dependent": "|" in f[1],
                    "flag_externally_dependent": bool(flags & BLK_XDEP),
                    "is_resolved": bool(flags & BLK_RESOLVED),
                    "is_anonymous": bool(flags & BLK_ANONYMOUS),
                    "has_attdefs": bool(flags & BLK_HAS_ATTDEFS),
                })
            elif kind == "LAYOUT":
                facts.layouts.append({
                    "name": f[1], "tab_order": _i(f[2]), "handle": f[3],
                    "device": f[4], "paper": f[5], "style_sheet": f[6],
                    "paper_w": _f(f[7]), "paper_h": _f(f[8]),
                    "paper_units": _i(f[9]), "rotation": _i(f[10]),
                    "plot_type": _i(f[11]),
                })
            elif kind == "E":
                facts.entities.append({"handle": f[1], "type": f[2],
                                       "layout": f[3], "layer": f[4]})
            elif kind == "T":
                facts.texts[f[1]] = {"type": f[2], "text": "\t".join(f[3:])}
            elif kind == "A":
                facts.attribs.append({"parent": f[1], "handle": f[2], "tag": f[3],
                                      "value": f[4], "layer": f[5]})
            elif kind == "I":
                facts.inserts.append({
                    "handle": f[1], "name": f[2], "insert": _pt(f[3]),
                    "sx": _f(f[4], 1.0), "sy": _f(f[5], 1.0), "sz": _f(f[6], 1.0),
                    "rotation_rad": _f(f[7], 0.0),
                    "normal": _pt(f[8]) or (0.0, 0.0, 1.0),
                    "layer": f[9], "layout": f[10],
                })
            elif kind == "ERR":
                facts.errors.append("AutoLISP probe error: " + "\t".join(f[1:]))
            elif kind == "END":
                facts.end_count = _i(f[1])
            else:
                facts.unparsed_lines += 1
        except IndexError:
            facts.unparsed_lines += 1
    if not facts.began:
        facts.errors.append("probe BEGIN marker missing")
    if facts.end_count is None:
        facts.errors.append("probe END marker missing: probe did not complete")
    elif facts.end_count != len(facts.entities):
        facts.errors.append(
            f"probe END count {facts.end_count} != entity records {len(facts.entities)}")
    if facts.unparsed_lines:
        facts.errors.append(f"{facts.unparsed_lines} probe lines could not be parsed")
    return facts


XREF_RESOLVE_RE = re.compile(r'^Resolve Xref "(?P<name>[^"]+)":\s*(?P<path>.*)$')
XREF_LOADED_RE = re.compile(r'^"(?P<name>[^"]+)" loaded:\s*(?P<path>.*)$')
XREF_NOTFOUND_RE = re.compile(r'^"(?P<file>[^"]+)" cannot be found\.?\s*$')
FONT_SUBST_RE = re.compile(r"^Substituting \[(?P<sub>[^\]]+)\] for \[(?P<orig>[^\]]+)\]")
CIRCULAR_RE = re.compile(r'^Breaking circular reference from "(?P<name>[^"]+)" to "(?P<to>[^"]+)"')


def parse_console_messages(stdout: str) -> dict:
    """Extract AutoCAD's own open-time XREF resolution and font substitution."""
    resolve: list[dict] = []
    loaded: list[dict] = []
    not_found: list[str] = []
    font_subs: list[dict] = []
    circular: list[dict] = []
    for raw in stdout.splitlines():
        line = raw.strip()
        if m := CIRCULAR_RE.match(line):
            circular.append({"name": m["name"], "to": m["to"]})
        elif m := XREF_RESOLVE_RE.match(line):
            resolve.append({"name": m["name"], "stored_path": m["path"].strip()})
        elif m := XREF_LOADED_RE.match(line):
            loaded.append({"name": m["name"], "path": m["path"].strip()})
        elif m := XREF_NOTFOUND_RE.match(line):
            not_found.append(m["file"])
        elif m := FONT_SUBST_RE.match(line):
            font_subs.append({"substitute": m["sub"], "original": m["orig"]})
    return {"xref_resolve": resolve, "xref_loaded": loaded,
            "xref_not_found": not_found, "font_substitutions": font_subs,
            "circular_broken": circular}


# ------------------------------------------------------------ session

@dataclass
class ProbeResult:
    ok: bool
    facts: DwgFacts
    console: dict
    run: CoreConsoleRun
    tsv_path: Path
    dxf_path: Path | None
    error: str | None = None


def probe_and_export(accoreconsole: Path, dwg: Path, work_dir: Path,
                     dxf_out: Path | None, timeout_s: int = 600) -> ProbeResult:
    """Run the probe (and optional DXFOUT) against ``dwg`` opened read-only."""
    work_dir.mkdir(parents=True, exist_ok=True)
    tsv = work_dir / "probe.tsv"
    if tsv.exists():
        tsv.unlink()
    if dxf_out is not None and dxf_out.exists():
        dxf_out.unlink()
    lines = probe_script_lines(tsv, dxf_out)
    expected = [tsv] + ([dxf_out] if dxf_out is not None else [])
    run = run_script(accoreconsole, lines, input_drawing=dwg, work_dir=work_dir,
                     timeout_s=timeout_s, expected_outputs=expected,
                     readonly=True)
    facts = parse_probe_tsv(tsv)
    console = parse_console_messages(run.stdout)
    err = run.error
    if not err and facts.errors:
        err = "; ".join(facts.errors)
    return ProbeResult(ok=run.ok and facts.complete, facts=facts, console=console,
                       run=run, tsv_path=tsv,
                       dxf_path=dxf_out if dxf_out is not None and dxf_out.is_file() else None,
                       error=err)
