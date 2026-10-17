"""PHASE 11 - PDF generation with AutoCAD native plotting (DWG To PDF.pc3).

The plot configuration is never chosen silently: every layout gets a plan
with the device, media, area, scale, plot style and the *reason* for each
choice, written to the outputs.  Prompt sequences were verified on
AutoCAD 2027 (see docs/ENGINEERING_NOTES.md).

Safety: if any answer is rejected by a -PLOT prompt, the remaining script
lines would run as commands (e.g. "E" = ERASE).  The source is opened
read-only and never saved, so it cannot be harmed, but later plots in the
same session could be.  The console is therefore scanned for rejected
input and, if any is found, every plot of that drawing is redone in its
own isolated session.
"""
from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .coreconsole import run_script

DEVICE = "DWG To PDF.pc3"
# exact media names accepted by DWG To PDF.pc3 on AutoCAD 2027 (queried with
# "-PLOT ... ?" and stored; env_check re-verifies the list at runtime)
MEDIA_RE = re.compile(r"^(?P<fam>.+?) \((?P<w>[\d.]+) x (?P<h>[\d.]+) (?P<u>MM|Inches)\)$")
PREFERRED_FAMILIES = ("ISO full bleed", "ISO", "ANSI full bleed", "ARCH full bleed", "ANSI", "ARCH")
MODEL_MEDIA = ("ISO full bleed A1 (841.00 x 594.00 MM)", "ISO full bleed A1 (594.00 x 841.00 MM)")

REJECTED_INPUT_RE = re.compile(r"(Unknown command|Invalid option keyword|Requires|Invalid input|"
                               r"not a valid|Point or option keyword required)", re.I)

DEFAULT_MEDIA = [
    "ISO full bleed A0 (841.00 x 1189.00 MM)", "ISO full bleed A0 (1189.00 x 841.00 MM)",
    "ISO full bleed A1 (594.00 x 841.00 MM)", "ISO full bleed A1 (841.00 x 594.00 MM)",
    "ISO full bleed A2 (420.00 x 594.00 MM)", "ISO full bleed A2 (594.00 x 420.00 MM)",
    "ISO full bleed A3 (297.00 x 420.00 MM)", "ISO full bleed A3 (420.00 x 297.00 MM)",
    "ISO full bleed A4 (210.00 x 297.00 MM)", "ISO full bleed A4 (297.00 x 210.00 MM)",
    "ISO full bleed A5 (148.00 x 210.00 MM)", "ISO full bleed A5 (210.00 x 148.00 MM)",
    "ISO full bleed B1 (707.00 x 1000.00 MM)", "ISO full bleed B1 (1000.00 x 707.00 MM)",
    "ISO full bleed 2A0 (1189.00 x 1682.00 MM)", "ISO full bleed 2A0 (1682.00 x 1189.00 MM)",
    "ANSI full bleed D (22.00 x 34.00 Inches)", "ANSI full bleed D (34.00 x 22.00 Inches)",
    "ANSI full bleed E (34.00 x 44.00 Inches)", "ANSI full bleed E (44.00 x 34.00 Inches)",
    "ARCH full bleed D (24.00 x 36.00 Inches)", "ARCH full bleed D (36.00 x 24.00 Inches)",
    "ARCH full bleed E1 (30.00 x 42.00 Inches)", "ARCH full bleed E1 (42.00 x 30.00 Inches)",
]


def media_dims_mm(name: str) -> tuple[float, float] | None:
    m = MEDIA_RE.match(name)
    if not m:
        return None
    k = 25.4 if m["u"] == "Inches" else 1.0
    return float(m["w"]) * k, float(m["h"]) * k


def match_media(w_mm: float, h_mm: float, media: list[str], tol: float = 1.0) -> str | None:
    """Find a media whose (w, h) equals the layout paper (same orientation)."""
    cands = []
    for name in media:
        d = media_dims_mm(name)
        if d and abs(d[0] - w_mm) <= tol and abs(d[1] - h_mm) <= tol:
            fam = MEDIA_RE.match(name)["fam"]
            rank = next((i for i, p in enumerate(PREFERRED_FAMILIES) if fam.startswith(p)), 99)
            cands.append((rank, name))
    return sorted(cands)[0][1] if cands else None


def plot_styles_dir() -> Path | None:
    appdata = Path(os.environ.get("APPDATA", ""))
    for d in appdata.glob("Autodesk/AutoCAD 2027/R*/enu/Plot Styles"):
        if d.is_dir():
            return d
    return None


@dataclass
class PlotPlan:
    index: int
    layout: str
    is_model: bool
    plot: bool
    skip_reason: str | None
    media: str | None
    orientation: str          # "L" / "P"
    area: str                 # "E" extents / "L" layout
    scale: str                # "F" fit / "1:1"
    offset: str               # "C" / "0,0"
    style_table: str          # "." for none, or a CTB/STB name
    lineweights: bool = True
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    expected_page_mm: tuple[float, float] | None = None
    out_name: str = ""
    window: tuple[tuple[float, float], tuple[float, float]] | None = None

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items()}

    def script(self, out_pdf: Path) -> list[str]:
        lines = ["-PLOT", "Y", self.layout, DEVICE, self.media, "M", self.orientation, "N",
                 self.area]
        if self.area == "W" and self.window:
            (x0, y0), (x1, y1) = self.window
            lines += [f"{x0:.6f},{y0:.6f}", f"{x1:.6f},{y1:.6f}"]
        lines += [self.scale, self.offset, "Y", self.style_table,
                 "Y" if self.lineweights else "N"]
        if self.is_model:
            lines += ["A"]                       # shade plot: As displayed
        else:
            lines += ["N", "N", "N"]             # scale lw, paper first, hide paperspace
        lines += [str(out_pdf), "N", "Y"]        # file, save page setup, proceed
        return lines


CORE_FRACTION_LIMIT = 0.01   # content core < 1 % of plotted extents -> unreadable sheet


def make_plans(layouts: list[dict], layout_entity_counts: dict[str, int],
               model_extents: tuple | None, media: list[str],
               model_core: tuple | None = None) -> list[PlotPlan]:
    """``model_core`` = robust (5-95 percentile) model-space content box
    ((x0, y0), (x1, y1)); when it is tiny relative to the full extents a
    second, window plot of the core is planned next to the faithful one."""
    styles_dir = plot_styles_dir()
    plans: list[PlotPlan] = []
    paper = sorted([l for l in layouts if not l.get("is_model") and l["name"] != "Model"],
                   key=lambda l: (l.get("tab_order") or 0, l["name"]))
    model = PlotPlan(0, "Model", True, True, None, None, "L", "E", "F", "C", ".", out_name="L00_Model")
    n_model = layout_entity_counts.get("Model", 0)
    if n_model == 0:
        model.plot = False
        model.skip_reason = "MODEL_EMPTY: model space contains no entities; nothing to plot"
    else:
        w = h = None
        if model_extents:
            (x0, y0, *_), (x1, y1, *_) = model_extents
            w, h = x1 - x0, y1 - y0
        land = w is None or h is None or w >= h
        model.media = MODEL_MEDIA[0] if land else MODEL_MEDIA[1]
        model.orientation = "L" if land else "P"
        model.expected_page_mm = (841.0, 594.0) if land else (594.0, 841.0)
        model.reasons = [
            "Model space has no paper size of its own: plotted to extents, fit to ISO A1 "
            f"({'landscape' if land else 'portrait'} by extents aspect)",
            "no plot style table (colours preserved for visual QA)",
        ]
    plans.append(model)
    if model.plot and model_core and model_extents:
        (cx0, cy0), (cx1, cy1) = model_core
        (x0, y0, *_), (x1, y1, *_) = model_extents
        full = max(x1 - x0, y1 - y0, 1e-12)
        core = max(cx1 - cx0, cy1 - cy0)
        frac = core / full
        if frac < CORE_FRACTION_LIMIT and core > 0:
            model.warnings.append(
                f"CONTENT_TOO_SMALL_ON_SHEET: the main content occupies {frac:.4%} of the plotted "
                "extents (distant entities stretch the extents); an additional window plot of the "
                "content core is produced")
            pad = 0.05 * core
            land = (cx1 - cx0) >= (cy1 - cy0)
            core_plan = PlotPlan(len(plans) + 100, "Model", True, True, None,
                                 MODEL_MEDIA[0] if land else MODEL_MEDIA[1], "L" if land else "P",
                                 "W", "F", "C", ".", out_name="L00_Model_core",
                                 window=((cx0 - pad, cy0 - pad), (cx1 + pad, cy1 + pad)),
                                 expected_page_mm=(841.0, 594.0) if land else (594.0, 841.0))
            core_plan.reasons.append("window plot of the robust (5-95 percentile) content box, "
                                     "padded 5 %, fit to ISO A1 - a QA view, not a CAD sheet")
            plans.append(core_plan)
    for i, l in enumerate(paper, start=1):
        p = PlotPlan(i, l["name"], False, True, None, None, "L", "L", "1:1", "0,0", ".",
                     out_name=f"L{i:02d}_{re.sub(r'[^A-Za-z0-9_-]+', '_', l['name'])[:40]}")
        n = layout_entity_counts.get(l["name"], 0)
        # the overall paper-space viewport (id 1) is always present
        if n <= 1:
            p.plot = False
            p.skip_reason = (f"LAYOUT_EMPTY: layout '{l['name']}' contains no entities besides "
                             "its paper-space viewport; nothing to plot")
            plans.append(p)
            continue
        pw, ph = l.get("paper_w") or 0.0, l.get("paper_h") or 0.0
        if l.get("paper_units") == 0:          # inches
            pw, ph = pw * 25.4, ph * 25.4
        rot = l.get("rotation") or 0
        if rot in (1, 3):                      # 90 degree plot rotation swaps sheet axes
            pw, ph = ph, pw
        land = pw >= ph
        med = match_media(max(pw, ph), min(pw, ph), media) if pw and ph else None
        if med:
            p.media = med
            p.orientation = "L" if land else "P"
            p.expected_page_mm = (max(pw, ph), min(pw, ph)) if land else (min(pw, ph), max(pw, ph))
            p.reasons.append(f"layout paper {pw:.1f} x {ph:.1f} mm mapped to '{med}' "
                             f"({'landscape' if land else 'portrait'}), plotted at 1:1, area Layout")
        else:
            p.media = MODEL_MEDIA[0] if land else MODEL_MEDIA[1]
            p.orientation = "L" if land else "P"
            p.area, p.scale, p.offset = "E", "F", "C"
            p.expected_page_mm = (841.0, 594.0) if land else (594.0, 841.0)
            p.warnings.append(f"PAPER_SUBSTITUTED: layout paper '{l.get('paper')}' "
                              f"({pw:.1f} x {ph:.1f} mm) has no DWG To PDF equivalent; plotted to "
                              "extents, fit to ISO A1 instead - scale is NOT 1:1")
        sheet = l.get("style_sheet") or ""
        if sheet:
            if styles_dir and (styles_dir / sheet).is_file():
                p.style_table = sheet
                p.reasons.append(f"layout's own plot style table '{sheet}' used")
            else:
                p.warnings.append(f"PLOT_STYLE_MISSING: layout assigns '{sheet}' which is not in "
                                  f"{styles_dir}; plotted without a plot style table")
        else:
            p.reasons.append("layout assigns no plot style table; none used")
        dev = l.get("device") or ""
        if dev and dev.lower() not in ("dwg to pdf.pc3", "none", "none_device"):
            p.reasons.append(f"layout device '{dev}' replaced by {DEVICE} for PDF output "
                             "(paper size and scale kept)")
        plans.append(p)
    return plans


@dataclass
class PlotRun:
    plan: PlotPlan
    pdf: Path | None
    ok: bool
    error: str | None
    isolated_retry: bool = False


def run_plots(accoreconsole: Path, dwg: Path, plans: list[PlotPlan], work_dir: Path,
              timeout_s: int = 900) -> tuple[list[PlotRun], dict]:
    work_dir.mkdir(parents=True, exist_ok=True)
    active = [p for p in plans if p.plot]
    runs: dict[int, PlotRun] = {}
    meta = {"sessions": 0, "rejected_input_detected": False, "console_errors": []}
    if not active:
        return [PlotRun(p, None, False, p.skip_reason) for p in plans], meta

    def session(sel: list[PlotPlan], sub: str) -> tuple[bool, str]:
        d = work_dir / sub
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        lines = ["FILEDIA", "0", "CMDDIA", "0", "BACKGROUNDPLOT", "0"]
        expected = []
        for p in sel:
            out = d / f"{p.out_name}.pdf"
            expected.append(out)
            lines += p.script(out)
        lines.append('(princ "@@PLOT_END")')
        run = run_script(accoreconsole, lines, input_drawing=dwg, work_dir=d,
                         timeout_s=timeout_s, expected_outputs=None, readonly=True)
        meta["sessions"] += 1
        rejected = [m.group(0) for m in REJECTED_INPUT_RE.finditer(run.stdout)]
        if rejected:
            meta["rejected_input_detected"] = True
            meta["console_errors"].extend(rejected[:10])
        for p, out in zip(sel, expected):
            ok = out.is_file() and out.stat().st_size > 0
            runs[p.index] = PlotRun(p, out if ok else None, ok,
                                    None if ok else (run.error or "PDF not produced"))
        return (not rejected and run.returncode == 0), run.stdout

    clean, _ = session(active, "batch")
    if not clean:
        for p in active:
            session([p], f"iso_{p.index:02d}")
            runs[p.index].isolated_retry = True
    else:
        for p in active:
            if not runs[p.index].ok:
                session([p], f"iso_{p.index:02d}")
                runs[p.index].isolated_retry = True
    out = []
    for p in plans:
        out.append(runs.get(p.index) or PlotRun(p, None, False, p.skip_reason))
    return out, meta
