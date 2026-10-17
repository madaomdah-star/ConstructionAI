"""The ANALYZE & PREPARE FOR AI pipeline (quality gates 1-10).

Each gate resolves to VERIFIED / VERIFIED_WITH_WARNINGS / INCOMPLETE /
FAILED / REQUIRES_REVIEW from explicit checks.  One AutoCAD process per
drawing session (isolation); source SHA-256 verified before and after every
session (non-destructive proof); checkpoints allow resuming without
repeating verified, unchanged AutoCAD work.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import tempfile
import time
import traceback
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from . import __version__
from .acad_session import DwgFacts, parse_console_messages, parse_probe_tsv, probe_and_export
from .db import Database
from .dxf_reader import collect_facts, read_dxf
from .env_check import EnvironmentReport, run_environment_check
from .extract import extract, robust_core
from .fidelity import compare
from .findings import Check, Finding, StageResult
from .outputs import chunk_records, make_dirs, read_back_count, safe_name, slug_for, write_json
from .pdf_check import render_preview, validate_pdf
from .plot import DEFAULT_MEDIA, make_plans, run_plots
from .scanner import ScanReport, scan_project, sha256_file
from .semantics import classify_drawing, detect_revisions, extract_title_block
from .spatial import SpatialIndex
from .statuses import Severity, StageStatus, worst
from .text_quality import FontIndex, check_styles, font_search_dirs
from .units import determine_units
from .xref import DrawingNode, analyze

PIPELINE_VERSION = f"{__version__}+p1"
GUI_STAGES = ["Discovery", "AutoCAD", "XREF", "DXF", "PDF", "Geometry", "Text", "JSON", "QA",
              "Final Verification"]
log = logging.getLogger("cad_ai")


@dataclass
class Config:
    project_root: Path
    selected_files: list[Path] | None = None       # None => every DWG/DXF in the project
    output_dir: Path | None = None
    workers: int = 2
    timeout_s: int = 1800
    make_pdf: bool = True
    previews: bool = True
    resume: bool = True
    chunk_size: int = 5000
    run_env_smoke: bool = True
    retry_failed_only: bool = False


@dataclass
class DrawingState:
    file_id: str
    rel_path: str
    path: Path
    slug: str
    sha256: str | None
    mtime: float | None
    selected: bool
    added_as_dependency: bool = False
    facts: DwgFacts | None = None
    console: dict = field(default_factory=dict)
    dxf_path: Path | None = None
    work_dir: Path | None = None
    stages: dict[str, StageResult] = field(default_factory=dict)
    data: dict = field(default_factory=dict)
    user_errors: list[str] = field(default_factory=list)
    reused_checkpoint: bool = False

    def stage(self, name: str) -> StageResult:
        if name not in self.stages:
            self.stages[name] = StageResult(name)
        return self.stages[name]

    def status(self) -> StageStatus:
        vals = [s.status for s in self.stages.values() if s.status not in
                (StageStatus.PENDING, StageStatus.RUNNING)]
        return worst(vals) if vals else StageStatus.PENDING


def _ascii(p: Path) -> bool:
    try:
        str(p).encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


def _gui(status: StageStatus | str) -> str:
    s = status.value if isinstance(status, StageStatus) else status
    return {"VERIFIED": "Verified", "VERIFIED_WITH_WARNINGS": "Warning",
            "REQUIRES_REVIEW": "Warning", "INCOMPLETE": "Incomplete", "FAILED": "Failed",
            "RUNNING": "Running", "PENDING": "Pending"}.get(s, s)


class Pipeline:
    def __init__(self, cfg: Config, progress: Callable[[dict], None] | None = None,
                 cancel: Callable[[], bool] | None = None):
        self.cfg = cfg
        self.root = Path(cfg.project_root).resolve()
        self.out = Path(cfg.output_dir or (self.root.parent / f"{self.root.name}_AI_PROJECT")).resolve()
        self.progress = progress or (lambda e: None)
        self.cancel = cancel or (lambda: False)
        self.dirs = make_dirs(self.out)
        self.gates: dict[str, StageResult] = {}
        self.drawings: dict[str, DrawingState] = {}
        self.env: EnvironmentReport | None = None
        self.scan: ScanReport | None = None
        self.xref = None
        self.project_findings: list[Finding] = []
        self.started = time.time()
        self.unhandled: list[str] = []
        self._ckpt: dict[str, set[str]] = {}
        self._setup_logging()
        self.db = Database(self.out / "10_LOGS" / "processing.db")
        work = self.out / "_work"
        if not _ascii(work):
            work = Path(tempfile.gettempdir()) / "cadaip_work" / hashlib.sha1(
                str(self.out).encode("utf-8")).hexdigest()[:10]
        if not _ascii(work):
            raise RuntimeError("no ASCII-only working folder available for AutoCAD scripts "
                               f"(output: {self.out}, temp: {tempfile.gettempdir()})")
        self.work = work
        self.work.mkdir(parents=True, exist_ok=True)

    # ----------------------------------------------------------- plumbing
    def _setup_logging(self) -> None:
        log.setLevel(logging.DEBUG)
        logf = self.dirs["10_LOGS"] / "pipeline.log"
        if not any(isinstance(h, logging.FileHandler) and Path(h.baseFilename) == logf
                   for h in log.handlers):
            # close handlers of finished runs so repeated runs (GUI RETRY,
            # 50+ drawing batches) do not leak handles or duplicate lines
            for h in list(log.handlers):
                if isinstance(h, logging.FileHandler):
                    try:
                        h.close()
                    except Exception:
                        pass
                    log.removeHandler(h)
            h = logging.FileHandler(logf, encoding="utf-8")
            h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            log.addHandler(h)

    def emit(self, **ev) -> None:
        try:
            self.progress(ev)
        except Exception:
            log.exception("progress callback failed")

    def gate(self, key: str, gui: str) -> StageResult:
        st = StageResult(key)
        st.status = StageStatus.RUNNING
        self.gates[key] = st
        self.emit(type="stage", stage=gui, status="Running")
        return st

    def close_gate(self, st: StageResult, gui: str, per_drawing: bool = False) -> StageStatus:
        st.resolve()
        if per_drawing and st.status == StageStatus.FAILED:
            # some drawings failed but others succeeded: the gate is INCOMPLETE,
            # FAILED only when no drawing passed this gate
            if any(c.status.is_terminal_ok or c.status == StageStatus.REQUIRES_REVIEW for c in st.checks):
                st.status = StageStatus.INCOMPLETE
        self.emit(type="stage", stage=gui, status=_gui(st.status), detail=st.status.value)
        log.info("gate %s -> %s", st.stage, st.status.value)
        for c in st.checks:
            self.db.add_validation(self.project_id, None, st.stage, c.name, c.status.value,
                                   c.detail, {"expected": str(c.expected)[:500],
                                              "found": str(c.found)[:500]})
        return st.status

    def record_finding(self, f: Finding, file_id: str | None) -> None:
        table = "errors" if f.severity in (Severity.ERROR, Severity.CRITICAL) else "warnings"
        self.db.add_finding(table, self.project_id, file_id, f.stage, f.severity.value, f.message,
                            f.expected, f.found, f.why_it_matters, f.requires_review)

    def guarded(self, d: DrawingState | None, stage: str, fn, *a, **kw):
        """Run fn; convert exceptions into explained findings + full technical log."""
        try:
            return fn(*a, **kw)
        except Exception as exc:
            tb = traceback.format_exc()
            log.error("unhandled exception in %s (%s):\n%s", stage, d.rel_path if d else "-", tb)
            self.unhandled.append(f"{stage}: {exc!r}")
            if d is not None:
                st = d.stage(stage)
                st.finding(severity=Severity.ERROR, code="INTERNAL_ERROR",
                           message=f"The {stage} step failed for {d.rel_path} because of an internal "
                                   f"error ({type(exc).__name__}). Other drawings are unaffected.",
                           expected=f"{stage} completes", found=repr(exc)[:400],
                           why_it_matters=f"{stage} outputs for this drawing are missing or partial",
                           affected={"drawing": d.rel_path}, auto_resolvable=False,
                           requires_review=True, affects_ai_reliability=True, technical=tb)
                st.resolve()
            return None

    # ------------------------------------------------------------ run
    def run(self) -> dict:
        self.project_id = "P" + hashlib.sha1(str(self.root).lower().encode("utf-8")).hexdigest()[:10]
        log.info("=== run %s root=%s out=%s version=%s", self.project_id, self.root, self.out,
                 PIPELINE_VERSION)
        self.gate_discovery()
        self.gate_environment()
        acad_ok = self.gates["autocad_environment"].status.is_terminal_ok
        if acad_ok:
            self.stage_probe_all()
            self.gate_xref()
            self.stage_dxf_and_extraction()
            if self.cfg.make_pdf:
                self.stage_pdf()
            else:
                st = self.gate("pdf_output", "PDF")
                st.add(Check("pdf_disabled", StageStatus.REQUIRES_REVIEW, "PDF generation", "disabled by user"))
                self.close_gate(st, "PDF")
            self.stage_write_outputs()
        else:
            for g in ("XREF", "DXF", "PDF", "Geometry", "Text", "JSON", "QA"):
                self.emit(type="stage", stage=g, status="Failed", detail="AutoCAD environment not verified")
        result = self.finalize()
        self.db.close()
        return result

    # ------------------------------------------------------------ gate 1
    def gate_discovery(self) -> None:
        st = self.gate("project_discovery", "Discovery")
        exclude = [self.out] if self._inside(self.out, self.root) else []
        # deterministic project id (root path) so checkpoints match across runs
        self.scan = scan_project(self.root, db=self.db, project_id=self.project_id, hash_bytes=True,
                                 exclude_dirs=exclude)
        self.project_id = self.scan.project_id
        v = self.scan.validation
        st.add(Check("discovered_equals_indexed",
                     StageStatus.VERIFIED if v.matched else StageStatus.REQUIRES_REVIEW,
                     v.discovered_total, v.indexed_total, v.detail))
        for cat, d in sorted(v.by_category.items()):
            st.add(Check(f"category_{cat}", StageStatus.VERIFIED if d["difference"] == 0
                         else StageStatus.REQUIRES_REVIEW, d["discovered"], d["indexed"]))
        if exclude:
            st.metrics["excluded_dirs"] = [str(p) for p in exclude]
        for r in self.scan.records:
            if r.access_status != "OK":
                st.finding(severity=Severity.WARNING, code="FILE_UNREADABLE",
                           message=f"{r.rel_path} could not be fully read ({r.access_status}).",
                           expected="readable file", found=f"{r.access_status}: {r.scan_error}",
                           why_it_matters="its contents cannot be analysed or used to resolve references",
                           affected={"file": r.rel_path}, auto_resolvable=False, requires_review=True,
                           affects_ai_reliability=True)
        for grp in self.scan.duplicates.same_name_diff_content:
            st.finding(severity=Severity.WARNING, code="SAME_NAME_DIFFERENT_CONTENT",
                       message=f"{len(grp)} files share a name but differ in content: {', '.join(grp)}",
                       expected="unique file names or identical copies", found="; ".join(grp),
                       why_it_matters="XREFs resolved by file name could pick the wrong file",
                       affected={"files": grp}, auto_resolvable=False, requires_review=True,
                       affects_ai_reliability=True)
        for grp in self.scan.duplicates.identical_content:
            st.finding(severity=Severity.INFO, code="IDENTICAL_CONTENT_DIFFERENT_NAMES",
                       message=f"identical content under different names: {', '.join(grp)}",
                       expected="one copy per drawing", found="; ".join(grp),
                       why_it_matters="duplicate drawings can double-count quantities",
                       affected={"files": grp}, auto_resolvable=False, requires_review=False,
                       affects_ai_reliability=False)
        # selection
        recs = {r.full_path.lower(): r for r in self.scan.records}
        if self.cfg.selected_files:
            wanted = []
            for p in self.cfg.selected_files:
                rec = recs.get(str(Path(p).resolve()).lower())
                if rec is None:
                    st.finding(severity=Severity.ERROR, code="SELECTED_FILE_NOT_IN_PROJECT",
                               message=f"Selected file {p} is not inside the project folder or was not indexed.",
                               expected=f"a file under {self.root}", found=str(p),
                               why_it_matters="it cannot be processed with correct relative paths",
                               affected={"file": str(p)}, auto_resolvable=False, requires_review=True,
                               affects_ai_reliability=True)
                else:
                    wanted.append(rec)
        else:
            wanted = [r for r in self.scan.records if r.category in ("dwg", "dxf")]
        taken: set[str] = set()
        for r in sorted(wanted, key=lambda r: r.rel_path.lower()):
            self._add_drawing(r, taken, selected=True)
        st.metrics.update({"files": v.indexed_total, "drawings_selected": len(self.drawings),
                           "by_category": {k: d["indexed"] for k, d in v.by_category.items()}})
        self._taken = taken
        self.close_gate(st, "Discovery")
        self.emit(type="drawings", drawings=[{"file_id": d.file_id, "rel_path": d.rel_path}
                                             for d in self.drawings.values()])

    def _add_drawing(self, r, taken: set[str], selected: bool) -> DrawingState:
        d = DrawingState(r.file_id, r.rel_path, Path(r.full_path), slug_for(r.rel_path, taken),
                         r.sha256, r.modified_utc, selected, added_as_dependency=not selected)
        self.drawings[r.file_id] = d
        self.db.execute("INSERT INTO drawings(file_id, status, updated_utc) VALUES(?,?,?) "
                        "ON CONFLICT(file_id) DO UPDATE SET status=excluded.status",
                        (r.file_id, "PENDING", time.time()))
        return d

    @staticmethod
    def _inside(child: Path, parent: Path) -> bool:
        try:
            child.resolve().relative_to(parent.resolve())
            return True
        except ValueError:
            return False

    # ------------------------------------------------------------ gate 2
    def gate_environment(self) -> None:
        st = self.gate("autocad_environment", "AutoCAD")
        self.env = run_environment_check(workspace_drive=str(self.out.anchor),
                                         run_smoke_test=self.cfg.run_env_smoke)
        for c in self.env.checks:
            st.add(Check(c.name, c.status, None, c.detail, c.detail))
            if c.status not in (StageStatus.VERIFIED,):
                st.finding(severity=Severity.WARNING if c.status.is_terminal_ok else Severity.CRITICAL,
                           code=f"ENV_{c.name.upper()}", message=f"Environment check '{c.name}': {c.detail}",
                           expected="VERIFIED", found=c.status.value,
                           why_it_matters="AutoCAD-based conversion, probing or plotting may be unavailable",
                           affected={"check": c.name}, auto_resolvable=False,
                           requires_review=not c.status.is_terminal_ok, affects_ai_reliability=True)
        self.cc = self.env.selected_acad.coreconsole_exe if self.env.selected_acad else None
        pdfc = next((c for c in self.env.checks if c.name == "pdf_plotter"), None)
        self.media = (pdfc.evidence.get("media") if pdfc and pdfc.evidence.get("media") else DEFAULT_MEDIA)
        write_json(self.dirs["08_QA"] / "environment_report.json", self.env.to_dict())
        self.close_gate(st, "AutoCAD")

    # ------------------------------------------------------- probe (DWG)
    def _probe_one(self, d: DrawingState) -> DrawingState:
        st = d.stage("dwg_probe")
        d.work_dir = self.work / d.file_id
        tsv_keep = self.dirs["08_QA"] / d.slug / "dwg_probe.tsv"
        console_keep = self.dirs["10_LOGS"] / "autocad" / f"{d.slug}__probe.log"
        dxf_final = self.dirs["01_DXF"] / f"{d.slug}.dxf"
        if (self.cfg.resume and d.sha256 and tsv_keep.is_file() and dxf_final.is_file()
                and console_keep.is_file() and d.file_id in self._ckpt.get("dwg_probe", set())):
            d.facts = parse_probe_tsv(tsv_keep)
            d.console = parse_console_messages(console_keep.read_text(encoding="utf-8"))
            d.dxf_path = dxf_final
            d.reused_checkpoint = True
            st.add(Check("checkpoint_reused", StageStatus.VERIFIED,
                         "unchanged source (same SHA-256, same pipeline version)", "reused"))
            now = sha256_file(d.path)
            st.add(Check("source_unchanged", StageStatus.VERIFIED if now == d.sha256 else StageStatus.FAILED,
                         d.sha256, now, "current SHA-256 equals the SHA-256 recorded with the verified "
                                        "checkpoint (no AutoCAD session needed)"))
            st.resolve()
            return d
        before = sha256_file(d.path)
        if d.sha256 and before != d.sha256:
            st.finding(severity=Severity.WARNING, code="SOURCE_CHANGED_DURING_RUN",
                       message=f"{d.rel_path} changed between discovery and processing.",
                       expected=d.sha256, found=before,
                       why_it_matters="outputs describe the newer content, not the inventoried one",
                       affected={"drawing": d.rel_path}, auto_resolvable=False, requires_review=True,
                       affects_ai_reliability=True)
        dxf_tmp = d.work_dir / "export.dxf"
        res = probe_and_export(self.cc, d.path, d.work_dir, dxf_tmp, timeout_s=self.cfg.timeout_s)
        after = sha256_file(d.path)
        st.add(Check("source_unchanged", StageStatus.VERIFIED if after == before else StageStatus.FAILED,
                     before, after, "SHA-256 before/after the AutoCAD session"))
        d.facts = res.facts if res.facts.began else None
        d.console = res.console
        console_keep.parent.mkdir(parents=True, exist_ok=True)
        console_keep.write_text(res.run.stdout, encoding="utf-8")
        st.metrics = {"elapsed_s": round(res.run.elapsed_s, 2), "returncode": res.run.returncode}
        if not res.ok:
            msg = res.error or "unknown"
            friendly = (f"AutoCAD could not open or read {d.rel_path} "
                        f"(Core Console exit code {res.run.returncode}). The file may be corrupt, "
                        "from an unsupported version, or require an object enabler."
                        if res.run.returncode not in (0, None) else
                        f"AutoCAD read {d.rel_path} but the probe did not complete: {msg}")
            if res.run.error and "timed out" in res.run.error:
                friendly = (f"AutoCAD did not finish {d.rel_path} within {self.cfg.timeout_s}s; "
                            "the drawing may be extremely large or AutoCAD was waiting for input.")
            st.finding(severity=Severity.CRITICAL, code="DWG_PROBE_FAILED", message=friendly,
                       expected="AutoCAD opens the drawing and the probe completes",
                       found=msg[:500], why_it_matters="no data can be extracted from this drawing",
                       affected={"drawing": d.rel_path}, auto_resolvable=False, requires_review=True,
                       affects_ai_reliability=True,
                       technical=res.run.stdout[-4000:])
            d.user_errors.append(friendly)
            st.resolve()
            return d
        st.add(Check("probe_complete", StageStatus.VERIFIED, "BEGIN..END markers, counts consistent",
                     f"{len(d.facts.entities)} entities"))
        tsv_keep.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(res.tsv_path, tsv_keep)
        if res.dxf_path and res.dxf_path.is_file():
            shutil.move(str(res.dxf_path), dxf_final)
            d.dxf_path = dxf_final
        else:
            st.finding(severity=Severity.ERROR, code="DXF_NOT_PRODUCED",
                       message=f"AutoCAD did not produce a DXF for {d.rel_path}.",
                       expected="ASCII DXF 2018", found="no file",
                       why_it_matters="DXF-based extraction impossible for this drawing",
                       affected={"drawing": d.rel_path}, auto_resolvable=False, requires_review=True,
                       affects_ai_reliability=True)
        for fs in d.console.get("font_substitutions", []):
            d.data.setdefault("font_substitutions", []).append(fs)
        st.resolve()
        return d

    def _load_checkpoints(self, stage: str) -> None:
        """Read checkpoints on the main thread (SQLite connections are
        thread-bound; workers only read this in-memory set)."""
        ok = set()
        for d in self.drawings.values():
            if d.sha256 and self.db.checkpoint_valid(self.project_id, d.file_id, stage, d.sha256,
                                                     PIPELINE_VERSION):
                ok.add(d.file_id)
        self._ckpt[stage] = ok

    def stage_probe_all(self) -> None:
        self.emit(type="stage", stage="DXF", status="Running", detail="AutoCAD probe + DXF export")
        self._load_checkpoints("dwg_probe")
        pending = [d for d in self.drawings.values() if d.facts is None]
        self._run_parallel(pending, self._probe_one, "dwg_probe")
        # XREF dependencies outside the selection are probed too (closure)
        recs = {r.full_path.lower(): r for r in self.scan.records}
        for _ in range(10):
            added = []
            for d in list(self.drawings.values()):
                if not d.facts:
                    continue
                from .xref import resolve_stored_path
                index: dict[str, list[Path]] = {}
                for r in self.scan.records:
                    if r.category == "dwg":
                        index.setdefault(r.filename.lower(), []).append(Path(r.full_path))
                for b in d.facts.xref_blocks():
                    if b["is_xref_dependent"]:
                        continue
                    p, _, _ = resolve_stored_path(b["xref_path"], d.path.parent, index)
                    if p is None:
                        continue
                    rec = recs.get(str(p.resolve()).lower())
                    if rec and rec.file_id not in self.drawings:
                        added.append(self._add_drawing(rec, self._taken, selected=False))
                    elif rec is None:
                        self.project_findings.append(Finding(
                            stage="xref", severity=Severity.WARNING, code="XREF_OUTSIDE_PROJECT",
                            message=f"XREF '{b['name']}' of {d.rel_path} resolves outside the project folder.",
                            expected=f"a file under {self.root}", found=str(p),
                            why_it_matters="it is not inventoried; its content is not processed",
                            affected={"drawing": d.rel_path, "xref": b["name"]}, auto_resolvable=False,
                            requires_review=True, affects_ai_reliability=True))
            if not added:
                break
            self._load_checkpoints("dwg_probe")
            self.emit(type="drawings", drawings=[{"file_id": a.file_id, "rel_path": a.rel_path}
                                                 for a in added])
            self._run_parallel(added, self._probe_one, "dwg_probe")
        for d in self.drawings.values():
            if d.facts and d.sha256 and d.stage("dwg_probe").status.is_terminal_ok and not d.reused_checkpoint:
                self.db.checkpoint_done(self.project_id, d.file_id, "dwg_probe", d.sha256,
                                        PIPELINE_VERSION, d.stage("dwg_probe").status.value)

    def _run_parallel(self, items: list[DrawingState], fn, stage: str) -> None:
        if not items:
            return
        total = len(items)
        done = 0
        with ThreadPoolExecutor(max_workers=max(1, self.cfg.workers)) as ex:
            futs = {ex.submit(self.guarded, d, stage, fn, d): d for d in items}
            for fut in as_completed(futs):
                d = futs[fut]
                done += 1
                for f in d.stage(stage).findings:
                    self.record_finding(f, d.file_id)
                self.emit(type="drawing", file_id=d.file_id, rel_path=d.rel_path,
                          column={"dwg_probe": "DWG", "pdf": "PDF"}.get(stage, stage),
                          status=_gui(d.stage(stage).status), progress=(done, total, stage))
                if self.cancel():
                    log.warning("cancel requested")
                    for f2 in futs:
                        f2.cancel()

    # ------------------------------------------------------------ gate 3
    def gate_xref(self) -> None:
        st = self.gate("xref_resolution", "XREF")
        nodes = {fid: DrawingNode(fid, d.path, d.rel_path, d.facts, d.console)
                 for fid, d in self.drawings.items()}
        files = [Path(r.full_path) for r in self.scan.records]
        self.xref = analyze(nodes, files)
        st.checks.extend(self.xref.stage.checks)
        st.findings.extend(self.xref.stage.findings)
        st.findings.extend(f for f in self.project_findings if f.stage == "xref")
        st.metrics = self.xref.stage.metrics
        # per drawing XREF column
        for fid, d in self.drawings.items():
            ds = d.stage("xref")
            mine = [df for df in self.xref.definitions if df["host_file_id"] == fid]
            if d.facts is None:
                ds.add(Check("xref_analysed", StageStatus.FAILED, "probe data", "missing"))
            elif not mine:
                ds.add(Check("xref_definitions", StageStatus.VERIFIED, "none", 0))
            for df in mine:
                stt = {"RESOLVED": StageStatus.VERIFIED, "UNLOADED": StageStatus.VERIFIED_WITH_WARNINGS,
                       "MISSING": StageStatus.INCOMPLETE, "AMBIGUOUS": StageStatus.REQUIRES_REVIEW,
                       "RESOLUTION_CONFLICT": StageStatus.REQUIRES_REVIEW}[df["status"]]
                ds.add(Check(f"xref_{df['xref_name']}", stt, "resolved", df["status"]))
            for f in self.xref.stage.findings:
                if f.affected.get("drawing") == d.rel_path:
                    ds.findings.append(f)
            for cyc in self.xref.cycles:
                if fid in cyc:
                    ds.add(Check("xref_circular", StageStatus.REQUIRES_REVIEW, "acyclic", "circular"))
            ds.resolve()
            self.emit(type="drawing", file_id=fid, rel_path=d.rel_path, column="XREF",
                      status=_gui(ds.status))
        for f in st.findings:
            self.record_finding(f, None)
        x = self.dirs["06_XREF"]
        g = self.xref.graph
        write_json(x / "xref_graph.json", {
            "schema_version": "1.0", "kind": "xref_graph",
            "nodes": [{"id": n, **{k: v for k, v in g.nodes[n].items()}} for n in g.nodes],
            "edges": [{"source": a, "target": b, **g.edges[a, b]} for a, b in g.edges],
            "cycles": self.xref.cycles, "tree": self.xref.tree_text.splitlines()})
        write_json(x / "xref_definitions.json", {"schema_version": "1.0", "definitions": self.xref.definitions})
        write_json(x / "xref_instances.json", {"schema_version": "1.0",
                                               "coordinate_systems": "matrix_local_to_host maps XREF "
                                               "local (child WCS) to host WCS; matrix_local_to_root "
                                               "composes nested instances to the top host",
                                               "instances": self.xref.instances,
                                               "world_instances": self.xref.world_instances})
        write_json(x / "missing_xrefs.json", {"schema_version": "1.0", "missing": self.xref.missing()})
        (x / "xref_tree.txt").write_text(self.xref.tree_text or "(no XREF relationships)", encoding="utf-8")
        for df in self.xref.definitions:
            self.db.execute("INSERT INTO xrefs(project_id,parent_file_id,xref_name,stored_path,resolved_path,"
                            "child_file_id,status,is_overlay,nested_depth) VALUES(?,?,?,?,?,?,?,?,?)",
                            (self.project_id, df["host_file_id"], df["xref_name"], df["stored_path"],
                             df["resolved_path"], df["child_file_id"], df["status"],
                             int(df["reference_type"] == "overlay"), 1 if df["is_direct"] else 2))
        self.close_gate(st, "XREF")

    # -------------------------------------------- gates 4-6 (per drawing)
    def _analyse_one(self, d: DrawingState) -> DrawingState:
        if d.facts is None:
            for s in ("dxf_export", "geometry", "text"):
                d.stage(s).add(Check("prerequisite", StageStatus.FAILED, "DWG probe", "failed"))
                d.stage(s).resolve()
            return d
        fst = d.stage("dxf_export")
        if d.dxf_path is None:
            fst.add(Check("dxf_exists", StageStatus.FAILED, "DXF", "missing"))
            fst.resolve()
            return d
        rd = read_dxf(d.dxf_path)
        fx = collect_facts(rd.doc) if rd.doc is not None else None
        res = compare(d.rel_path, rd, d.facts, fx, d.console)
        d.stages["dxf_export"] = res
        d.data["dxf_facts"] = fx
        d.data["dxf_read"] = {"size_bytes": rd.size_bytes, "ascii": rd.is_ascii, "sections": rd.sections_found,
                              "recovered": rd.recovered, "audit_errors": rd.audit_errors,
                              "version": rd.doc.dxfversion if rd.doc else None}
        if rd.doc is None:
            return d
        # geometry
        gst = d.stage("geometry")
        ex = extract(rd.doc, d.file_id, d.rel_path)
        d.data["extraction"] = ex
        gst.metrics = ex.stats
        n_err = sum(1 for r in ex.records + ex.block_records if "GEOMETRY_EXTRACTION_ERROR" in r["flags"])
        gst.add(Check("all_layout_entities_extracted",
                      StageStatus.VERIFIED if len(ex.records) == len(fx.entities) else StageStatus.FAILED,
                      len(fx.entities), len(ex.records)))
        gst.add(Check("geometry_errors", StageStatus.VERIFIED if n_err == 0 else StageStatus.REQUIRES_REVIEW,
                      0, n_err))
        for u in ex.unsupported:
            gst.finding(severity=Severity.WARNING, code=u["status"],
                        message=f"{u['object_class']} object (handle {u['handle']}) on layer {u['layer']} "
                                f"cannot be fully interpreted.",
                        expected="an interpretable CAD object", found=u["reason"],
                        why_it_matters="its geometry/meaning is not available to the AI; only its "
                                       "existence, layer and location (if known) are recorded",
                        affected={"drawing": d.rel_path, "handle": u["handle"], "layer": u["layer"],
                                  "class": u["object_class"]},
                        auto_resolvable=False, requires_review=True, affects_ai_reliability=True)
        sanity_explain = {
            "ZERO_LENGTH": "zero-length geometry", "NAN_OR_INF_COORDINATE": "non-finite coordinates",
            "EXTREME_COORDINATE": "coordinates beyond 1e8 units", "DISTANT_ENTITY":
            "entity far away from the main drawing area (stretches extents)",
            "ZERO_AREA_CLOSED": "closed outline with zero area", "SELF_INTERSECTION":
            "self-intersecting outline", "DEGENERATE_POLYLINE": "polyline with < 2 vertices",
            "UNEXPECTED_Z": "non-zero Z in a 2D drawing", "DUPLICATE_GEOMETRY": "identical geometry repeated",
            "OPEN_BUT_ENDPOINTS_COINCIDE": "open polyline whose ends meet (broken closure)",
            "ZERO_RADIUS": "circle/arc of zero radius"}
        for code, items in ex.sanity.items():
            if code == "INFINITE_CONSTRUCTION_LINE":
                continue
            sev = Severity.ERROR if code == "NAN_OR_INF_COORDINATE" else Severity.WARNING
            handles = [i.get("handle") or i.get("handles") for i in items][:20]
            gst.finding(severity=sev, code=f"GEOMETRY_{code}",
                        message=f"{len(items)} case(s) of {sanity_explain.get(code, code)} in {d.rel_path}.",
                        expected="valid geometry", found=f"handles {handles}",
                        why_it_matters="geometry is reported as-is (never repaired); lengths, areas and "
                                       "extents involving these entities need human judgement",
                        affected={"drawing": d.rel_path, "handles": handles},
                        auto_resolvable=False, requires_review=code in ("NAN_OR_INF_COORDINATE",),
                        affects_ai_reliability=code not in ("DUPLICATE_GEOMETRY",))
        gst.resolve()
        # text
        tst = d.stage("text")
        texts = ex.texts
        fonts = FontIndex(font_search_dirs(self.env.selected_acad.root if self.env and self.env.selected_acad
                                           else None, self.root, d.path.parent),
                          [Path(r.full_path) for r in self.scan.records])
        style_status = check_styles(d.facts.styles, fonts)
        missing_fonts = {s.style: s.missing for s in style_status if s.missing}
        subs = d.console.get("font_substitutions", [])
        used_styles = Counter((t.get("style") or "Standard") for t in texts)
        bad_texts = [t for t in texts if t["issues"] and not all(i["code"] == "EMPTY_TEXT" for i in t["issues"])]
        empty = [t for t in texts if any(i["code"] == "EMPTY_TEXT" for i in t["issues"])]
        score = round(1 - (len(bad_texts) / len(texts)), 4) if texts else None
        d.data["text_quality"] = {
            "text_quality_score": score,
            "score_definition": "texts without encoding/garbling problems / all texts (empty texts "
                                "reported separately)",
            "text_count": len(texts), "problem_texts": len(bad_texts), "empty_texts": len(empty),
            "missing_fonts": missing_fonts, "autocad_font_substitutions": subs,
            "styles": [s.__dict__ for s in style_status], "styles_in_use": dict(used_styles)}
        dwg_layout_texts = len(d.facts.texts) + len(d.facts.attribs)
        json_layout_texts = len([t for t in texts if t.get("scope") == "layout"])
        tst.add(Check("text_count_vs_dwg",
                      StageStatus.VERIFIED if json_layout_texts == dwg_layout_texts else StageStatus.REQUIRES_REVIEW,
                      dwg_layout_texts, json_layout_texts,
                      "TEXT/MTEXT/ATTDEF/DIMENSION/MULTILEADER + ATTRIB in layouts"))
        tst.add(Check("text_quality", StageStatus.VERIFIED if not bad_texts else StageStatus.REQUIRES_REVIEW,
                      "no garbled/unreadable text", f"{len(bad_texts)} problem text(s)"))
        for t in bad_texts[:200]:
            tst.finding(severity=Severity.WARNING, code="TEXT_" + t["issues"][0]["code"],
                        message=f"Text {t['source']['handle']} in {d.rel_path} may be unreadable: "
                                f"{t['issues'][0]['detail']}",
                        expected="readable Unicode text", found=t["raw_text"][:120],
                        why_it_matters="an unreadable label can change the engineering meaning",
                        affected={"drawing": d.rel_path, "handle": t["source"]["handle"],
                                  "layer": t["source"]["layer"], "layout": t["source"]["layout"]},
                        auto_resolvable=False, requires_review=True, affects_ai_reliability=True)
        if empty:
            tst.finding(severity=Severity.INFO, code="TEXT_EMPTY",
                        message=f"{len(empty)} empty text object(s) in {d.rel_path}.",
                        expected="text content", found=str([t['source']['handle'] for t in empty][:20]),
                        why_it_matters="empty texts carry no information; listed for completeness",
                        affected={"drawing": d.rel_path}, auto_resolvable=False, requires_review=False,
                        affects_ai_reliability=False)
        for style, miss in missing_fonts.items():
            n = used_styles.get(style, 0)
            tst.finding(severity=Severity.WARNING, code="FONT_MISSING",
                        message=f"Text style '{style}' uses font(s) {miss} not found on this machine or in the "
                                f"project; {n} text(s) use this style.",
                        expected="font file available", found="not found in AutoCAD Fonts/Support, Windows "
                                                              "Fonts or the project",
                        why_it_matters="text CONTENT is extracted exactly, but the PDF/preview renders it with "
                                       "a substitute font, so its appearance (and Arabic shaping) may differ",
                        affected={"drawing": d.rel_path, "style": style, "texts_using_style": n},
                        auto_resolvable=False, requires_review=n > 0, affects_ai_reliability=False)
        tst.resolve()
        # units, title block, inference
        viewports = [{"scale_paper_per_model": r["derived_geometry"].get("scale_paper_per_model")}
                     for r in ex.records if r["cad_fact"]["type"] == "VIEWPORT"]
        hdr = {"INSUNITS": d.facts.header.get("INSUNITS"), "MEASUREMENT": d.facts.header.get("MEASUREMENT")}
        d.data["units"] = determine_units(hdr, texts, viewports)
        d.data["title_block"] = extract_title_block(texts)
        layer_counts = Counter(r["cad_fact"]["layer"] for r in ex.records)
        d.data["inference"] = classify_drawing(d.rel_path, d.facts.layers, dict(layer_counts), texts,
                                               d.data["title_block"])
        d.data["model_core"] = robust_core(ex.records)
        return d

    def stage_dxf_and_extraction(self) -> None:
        for gui in ("Geometry", "Text"):
            self.emit(type="stage", stage=gui, status="Running")
        items = list(self.drawings.values())
        for i, d in enumerate(items, 1):
            self.guarded(d, "dxf_export", self._analyse_one, d)
            for s in ("dxf_export", "geometry", "text"):
                for f in d.stage(s).findings:
                    self.record_finding(f, d.file_id)
            self.emit(type="drawing", file_id=d.file_id, rel_path=d.rel_path,
                      columns={"DXF": _gui(d.stage("dxf_export").status),
                               "Geometry": _gui(d.stage("geometry").status),
                               "Text": _gui(d.stage("text").status)},
                      progress=(i, len(items), "analysis"))
        for key, gui, sname in (("dxf_export", "DXF", "dxf_export"), ("entity_extraction", "Geometry", "geometry"),
                                ("text_extraction", "Text", "text")):
            st = self.gate(key, gui)
            for d in self.drawings.values():
                s = d.stage(sname)
                st.add(Check(d.rel_path, s.status if s.checks or s.findings else StageStatus.FAILED,
                             "VERIFIED", s.status.value))
            self.close_gate(st, gui, per_drawing=True)

    # ------------------------------------------------------------ gate 7
    def _plot_one(self, d: DrawingState) -> DrawingState:
        pst = d.stage("pdf")
        fx = d.data.get("dxf_facts")
        if fx is None or d.facts is None:
            pst.add(Check("prerequisite", StageStatus.FAILED, "DXF facts", "missing"))
            pst.resolve()
            return d
        counts = Counter(e["layout"] for e in fx.entities)
        plans = make_plans(fx.layouts, dict(counts), (fx.header["EXTMIN"], fx.header["EXTMAX"]),
                           self.media, d.data.get("model_core"))
        pdf_dir = self.dirs["02_PDF"] / d.slug
        prev_dir = self.dirs["09_PREVIEWS"] / d.slug
        plot_ckpt = (self.cfg.resume and d.sha256 and d.reused_checkpoint
                     and d.file_id in self._ckpt.get("pdf", set()))
        results = []
        if plot_ckpt and all((pdf_dir / f"{d.slug}__{p.out_name}.pdf").is_file() for p in plans if p.plot):
            runs = [type("R", (), {"plan": p, "pdf": (pdf_dir / f"{d.slug}__{p.out_name}.pdf") if p.plot else None,
                                   "ok": p.plot, "error": p.skip_reason, "isolated_retry": False})()
                    for p in plans]
            meta = {"sessions": 0, "reused_checkpoint": True}
        else:
            before = sha256_file(d.path)
            runs, meta = run_plots(self.cc, d.path, plans, d.work_dir / "plot", self.cfg.timeout_s)
            after = sha256_file(d.path)
            pst.add(Check("source_unchanged", StageStatus.VERIFIED if before == after else StageStatus.FAILED,
                          before, after, "SHA-256 before/after plotting sessions"))
        layout_idx = 0
        for r in runs:
            p = r.plan
            entry = {"layout": p.layout, "plan": p.to_dict(), "plotted": bool(r.pdf), "isolated_retry":
                     r.isolated_retry}
            if not p.plot:
                entry["status"] = "NOT_PLOTTED"
                entry["reason"] = p.skip_reason
                pst.add(Check(f"layout_{p.layout}_accounted", StageStatus.VERIFIED, "PDF or explicit reason",
                              p.skip_reason))
                results.append(entry)
                continue
            if not r.pdf:
                entry["status"] = "FAILED"
                entry["error"] = r.error
                pst.add(Check(f"layout_{p.layout}_pdf", StageStatus.FAILED, "PDF", r.error))
                pst.finding(severity=Severity.ERROR, code="PDF_NOT_PRODUCED",
                            message=f"Layout '{p.layout}' of {d.rel_path} could not be plotted. Geometry and "
                                    "text extraction are unaffected, but the PDF representation of this layout "
                                    "is missing.",
                            expected="one PDF page", found=str(r.error),
                            why_it_matters="visual QA and AI image-based review of this layout are not possible",
                            affected={"drawing": d.rel_path, "layout": p.layout}, auto_resolvable=False,
                            requires_review=True, affects_ai_reliability=True)
                results.append(entry)
                continue
            final = pdf_dir / f"{d.slug}__{p.out_name}.pdf"
            if r.pdf != final:
                final.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(r.pdf, final)
            v = validate_pdf(final, 1, p.expected_page_mm)
            entry.update(status=v["status"], pdf=str(final.relative_to(self.out)), validation=v)
            st_map = {"VERIFIED": StageStatus.VERIFIED, "REQUIRES_REVIEW": StageStatus.REQUIRES_REVIEW,
                      "FAILED": StageStatus.FAILED}
            pst.add(Check(f"layout_{p.layout}_{p.out_name}_pdf", st_map[v["status"]], "valid PDF", v["status"],
                          "; ".join(v["suspicious"])))
            for w in p.warnings:
                pst.finding(severity=Severity.WARNING, code=w.split(":")[0],
                            message=f"{d.rel_path} / {p.layout}: {w}", expected="faithful plot configuration",
                            found=w, why_it_matters="the PDF differs from how the layout is normally plotted",
                            affected={"drawing": d.rel_path, "layout": p.layout}, auto_resolvable=False,
                            requires_review=w.startswith(("PAPER_SUBSTITUTED",)),
                            affects_ai_reliability=False)
            for sline in v["suspicious"]:
                pst.finding(severity=Severity.WARNING, code="PDF_SUSPICIOUS_PAGE",
                            message=f"{d.rel_path} / {p.layout}: {sline}", expected="normal page content",
                            found=sline, why_it_matters="the page may not show what the AI expects",
                            affected={"drawing": d.rel_path, "layout": p.layout}, auto_resolvable=False,
                            requires_review=True, affects_ai_reliability=True)
            if self.cfg.previews:
                name = "model" if p.is_model and p.area != "W" else (
                    "model_core" if p.is_model else f"layout_{(layout_idx := layout_idx + 1):02d}")
                try:
                    entry["preview"] = render_preview(final, prev_dir / f"{name}.png")
                    entry["preview"]["png"] = str(Path(entry["preview"]["png"]).relative_to(self.out))
                except Exception as exc:
                    entry["preview_error"] = repr(exc)
            results.append(entry)
        d.data["pdf"] = {"plots": results, "meta": meta}
        if meta.get("rejected_input_detected"):
            pst.finding(severity=Severity.WARNING, code="PLOT_INPUT_REJECTED",
                        message=f"AutoCAD rejected a plot prompt answer for {d.rel_path}; every plot was redone "
                                "in an isolated session.",
                        expected="all prompts accepted", found="; ".join(meta.get("console_errors", [])[:5]),
                        why_it_matters="plot configuration may differ from the plan; see the plot log",
                        affected={"drawing": d.rel_path}, auto_resolvable=True, requires_review=False,
                        affects_ai_reliability=False)
        if not pst.checks:
            pst.add(Check("no_layouts", StageStatus.REQUIRES_REVIEW, "at least one layout", 0))
        pst.resolve()
        return d

    def stage_pdf(self) -> None:
        st = self.gate("pdf_output", "PDF")
        self._load_checkpoints("pdf")
        items = [d for d in self.drawings.values()]
        self._run_parallel(items, self._plot_one, "pdf")
        for d in items:
            s = d.stage("pdf")
            if d.sha256 and s.status.is_terminal_ok:
                self.db.checkpoint_done(self.project_id, d.file_id, "pdf", d.sha256, PIPELINE_VERSION,
                                        s.status.value)
            st.add(Check(d.rel_path, s.status, "VERIFIED", s.status.value))
        self.close_gate(st, "PDF", per_drawing=True)

    # ------------------------------------------------------------ outputs
    def _write_drawing(self, d: DrawingState) -> None:
        jst = d.stage("json")
        ex = d.data.get("extraction")
        fx = d.data.get("dxf_facts")
        jdir = self.dirs["03_JSON"] / d.slug
        if jdir.exists():
            shutil.rmtree(jdir)
        jdir.mkdir(parents=True)
        non_finite: list[str] = []
        chunk_refs = []
        chunk_of: dict[str, str] = {}
        if ex is not None:
            chunks = chunk_records(d.file_id, ex.records, self.cfg.chunk_size)
            if ex.block_records:
                for c in chunk_records(d.file_id, ex.block_records, self.cfg.chunk_size):
                    c["chunk_id"] = "BLOCKDEF__" + c["chunk_id"]
                    chunks.append(c)
            for c in chunks:
                rel = f"chunks/{c['chunk_id']}.json"
                tc = c.pop("type_counts")
                non_finite += write_json(jdir / rel, c, indent=None)
                for e in c["entities"]:
                    chunk_of[e["cad_fact"]["handle"]] = rel
                chunk_refs.append({"chunk_id": c["chunk_id"], "file": rel, "layout": c["layout"],
                                   "layer": c["layer"], "entity_count": c["entity_count"],
                                   "type_counts": tc, "bbox": c["bbox"]})
            # read-back proof
            written = 0
            for ref in chunk_refs:
                n, err = read_back_count(jdir / ref["file"])
                if err or n != ref["entity_count"]:
                    jst.add(Check(f"readback_{ref['chunk_id']}", StageStatus.FAILED, ref["entity_count"], n, err or ""))
                written += max(n, 0)
            expected = len(ex.records) + len(ex.block_records)
            jst.add(Check("entities_written_and_read_back",
                          StageStatus.VERIFIED if written == expected else StageStatus.FAILED, expected, written))
            # texts
            tq = d.data.get("text_quality", {})
            tdir = self.dirs["04_TEXT"] / d.slug
            non_finite += write_json(tdir / "texts.json", {
                "schema_version": "1.0", "kind": "texts", "drawing_id": d.file_id,
                "text_count": len(ex.texts), "text_quality_score": tq.get("text_quality_score"),
                "texts": ex.texts})
            md = [f"# Texts - {d.rel_path}", "", f"text_quality_score: {tq.get('text_quality_score')}", ""]
            by_layout: dict[str, list] = defaultdict(list)
            for t in ex.texts:
                by_layout[t["source"]["layout"]].append(t)
            for lay, ts in by_layout.items():
                md += [f"## {lay}", ""]
                for t in ts:
                    flag = f"  ⚠ {', '.join(i['code'] for i in t['issues'])}" if t["issues"] else ""
                    tag = f"[{t['tag']}] " if t.get("tag") else ""
                    md.append(f"- `{t['source']['handle']}` {t['entity_type']} {tag}"
                              f"(layer {t['source']['layer']}): {t['clean_text']!s}".replace("\n", " / ") + flag)
                md.append("")
            (tdir / "texts.md").write_text("\n".join(md), encoding="utf-8")
            write_json(tdir / "text_quality.json", tq)
            # geometry: quantities + sanity
            gdir = self.dirs["05_GEOMETRY"] / d.slug
            write_json(gdir / "quantities.json", self._quantities(d, ex))
            write_json(gdir / "sanity.json", {"counts": {k: len(v) for k, v in ex.sanity.items()},
                                              "items": ex.sanity, "unsupported": ex.unsupported})
            # spatial index
            sp = self.dirs["07_SPATIAL_INDEX"] / d.slug
            try:
                idx = SpatialIndex.build(sp, ex.records, chunk_of)
                n_idx = len(idx.entries)
                idx.close()
                with_bbox = sum(1 for r in ex.records if r["derived_geometry"].get("bbox"))
                jst.add(Check("spatial_index_complete", StageStatus.VERIFIED if n_idx == with_bbox
                              else StageStatus.FAILED, with_bbox, n_idx))
            except Exception as exc:
                jst.add(Check("spatial_index_complete", StageStatus.FAILED, "index", repr(exc)))
            # entity metadata in SQLite (no geometry blobs)
            self.db.executemany("INSERT OR REPLACE INTO entities_metadata(file_id,handle,etype,layer,space,chunk_path) "
                                "VALUES(?,?,?,?,?,?)",
                                [(d.file_id, r["cad_fact"]["handle"], r["cad_fact"]["type"], r["cad_fact"]["layer"],
                                  r["cad_fact"]["layout"], chunk_of.get(r["cad_fact"]["handle"]))
                                 for r in ex.records])
        if non_finite:
            jst.finding(severity=Severity.WARNING, code="NON_FINITE_VALUES",
                        message=f"{len(non_finite)} non-finite number(s) in {d.rel_path} were written as null.",
                        expected="finite numbers", found=", ".join(non_finite[:10]),
                        why_it_matters="JSON cannot represent NaN/Infinity; the affected values are unknown",
                        affected={"drawing": d.rel_path}, auto_resolvable=False, requires_review=True,
                        affects_ai_reliability=True)
        # QA files
        qdir = self.dirs["08_QA"] / d.slug
        for name in ("dwg_probe", "dxf_export", "geometry", "text", "pdf", "xref"):
            if name in d.stages:
                write_json(qdir / f"{name}.json", d.stages[name].to_dict())
        if ex is None:
            jst.add(Check("entity_data_written", StageStatus.FAILED, "entity chunks",
                          "none - drawing could not be read; only its failure record was written"))
        d.data["chunk_refs"] = chunk_refs
        jst.resolve()

    def _quantities(self, d: DrawingState, ex) -> dict:
        unit = d.data.get("units", {}).get("unit", "unknown")
        per_layer: dict[str, dict] = defaultdict(lambda: {"count": Counter(), "length": 0.0, "area": 0.0,
                                                          "closed_boundaries": 0, "length_sources": 0,
                                                          "area_sources": 0, "approximated": 0})
        blocks: Counter = Counter()
        for r in ex.records:
            f, g = r["cad_fact"], r["derived_geometry"]
            if f["layout"] != "Model":
                continue
            q = per_layer[f["layer"]]
            q["count"][f["type"]] += 1
            if isinstance(g.get("length"), (int, float)) and f["type"] not in ("XLINE", "RAY"):
                q["length"] += g["length"]
                q["length_sources"] += 1
                if g.get("length_method"):
                    q["approximated"] += 1
            if isinstance(g.get("area"), (int, float)) and f["type"] != "HATCH":
                q["area"] += g["area"]
                q["area_sources"] += 1
                q["closed_boundaries"] += 1
            if f["type"] == "INSERT":
                blocks[f["geometry"].get("block")] += 1
        hatch_area = sum(r["derived_geometry"].get("area") or 0 for r in ex.records
                         if r["cad_fact"]["type"] == "HATCH" and r["cad_fact"]["layout"] == "Model")
        return {
            "schema_version": "1.0", "drawing_id": d.file_id, "units": unit, "scope": "model space",
            "primitive_quantities": {
                lay: {"counts": dict(q["count"]),
                      "total_length": {"value": q["length"], "unit": unit, "sources": q["length_sources"],
                                       "method": "sum of entity lengths (curves flattened, sagitta 0.01 "
                                                 "units; arcs/circles exact)",
                                       "approximated_entities": q["approximated"]},
                      "closed_area": {"value": q["area"], "unit": f"{unit}^2", "sources": q["area_sources"],
                                      "method": "sum of areas of closed polylines/circles (shapely)",
                                      "note": "overlapping boundaries are not de-duplicated"},
                      "closed_boundaries": q["closed_boundaries"]}
                for lay, q in sorted(per_layer.items())},
            "hatch_area_total": {"value": hatch_area, "unit": f"{unit}^2",
                                 "method": "even-odd area of hatch boundaries"},
            "block_counts": dict(blocks),
            "engineering_quantities": {
                "status": "NOT_COMPUTED",
                "reason": "concrete volume, reinforcement tonnage, waterproofing and liner quantities need "
                          "thickness/depth/bar schedules that 2D geometry does not state; computing them "
                          "would require assumptions",
            },
            "confidence_note": "primitive quantities are exact sums of the extracted geometry; their "
                               "engineering meaning depends on layer usage and drafting practice",
        }

    def stage_write_outputs(self) -> None:
        st = self.gate("json_validation", "JSON")
        for d in self.drawings.values():
            self.guarded(d, "json", self._write_drawing, d)
        # revisions & project graph & per-drawing documents
        self.revisions = detect_revisions([
            {"drawing_id": d.file_id, "rel_path": d.rel_path, "sha256": d.sha256, "mtime": d.mtime,
             "title_block": d.data.get("title_block")} for d in self.drawings.values()])
        for d in self.drawings.values():
            self.guarded(d, "json", self._drawing_doc, d)
        self._project_graph()
        from .json_validate import validate_package
        self.json_report = validate_package(self.out, self.drawings)
        for c in self.json_report["checks"]:
            st.add(Check(c["name"], StageStatus[c["status"]], c.get("expected"), c.get("found"),
                         c.get("detail", "")))
        for d in self.drawings.values():
            jst = d.stage("json")
            bad = self.json_report["invalid_by_drawing"].get(d.file_id, [])
            jst.add(Check("schema_valid", StageStatus.VERIFIED if not bad else StageStatus.FAILED, 0, len(bad),
                          "; ".join(bad[:5])))
            jst.resolve()
            self.emit(type="drawing", file_id=d.file_id, rel_path=d.rel_path, column="JSON", status=_gui(jst.status))
        write_json(self.dirs["08_QA"] / "json_validation.json", self.json_report)
        self.close_gate(st, "JSON")

    def _drawing_doc(self, d: DrawingState) -> None:
        if d.facts is None:
            doc_status = StageStatus.FAILED
        else:
            doc_status = d.status()
        fx = d.data.get("dxf_facts")
        ex = d.data.get("extraction")
        xdefs = [x for x in (self.xref.definitions if self.xref else []) if x["host_file_id"] == d.file_id]
        missing_x = [x for x in xdefs if x["status"] in ("MISSING", "AMBIGUOUS")]
        dwg_layers = len(d.facts.layers) if d.facts else 0
        comp = {}
        if d.facts and ex is not None and fx is not None:
            n_all = len(ex.records) + len(ex.block_records)
            ok_geo = sum(1 for r in ex.records + ex.block_records
                         if r["support"] == "SUPPORTED" and "GEOMETRY_EXTRACTION_ERROR" not in r["flags"])
            dwg_txt = len(d.facts.texts) + len(d.facts.attribs)
            json_txt = len([t for t in ex.texts if t.get("scope") == "layout"])
            dwg_blocks = len([b for b in d.facts.blocks if not b["name"].lower().startswith(("*model_space", "*paper_space"))
                              and not b["is_xref_dependent"]])
            json_blocks = len([b for b in fx.blocks])
            comp = {
                "geometry_extraction": round(ok_geo / n_all, 6) if n_all else 1.0,
                "text_extraction": round(min(json_txt, dwg_txt) / dwg_txt, 6) if dwg_txt else 1.0,
                "layer_extraction": round(len(fx.layers) / dwg_layers, 6) if dwg_layers else 1.0,
                "block_extraction": round(min(json_blocks, dwg_blocks) / dwg_blocks, 6) if dwg_blocks else 1.0,
                "xref_extraction": round((len(xdefs) - len(missing_x)) / len(xdefs), 6) if xdefs else 1.0,
                "layout_extraction": round(len(fx.layouts) / len(d.facts.layouts), 6) if d.facts.layouts else 1.0,
                "unsupported_entities": len(ex.unsupported),
            }
            vals = [v for k, v in comp.items() if k != "unsupported_entities"]
            comp["overall"] = round(sum(vals) / len(vals), 6)
            comp["note"] = ("percentages describe extraction coverage only; the drawing status "
                            f"({doc_status.value}) is decided by the quality gates - e.g. a missing XREF "
                            "makes a drawing INCOMPLETE regardless of percentage")
            if missing_x and doc_status.is_terminal_ok:
                doc_status = StageStatus.INCOMPLETE
        findings = [f.to_dict() for s in d.stages.values() for f in s.findings]
        pdf = d.data.get("pdf", {})
        doc = {
            "schema_version": "1.0", "kind": "drawing", "drawing_id": d.file_id,
            "source": {"rel_path": d.rel_path, "full_path": str(d.path), "sha256": d.sha256,
                       "modified_utc": d.mtime, "selected_by_user": d.selected,
                       "added_as_xref_dependency": d.added_as_dependency,
                       "authoritative_reader": "AutoCAD 2027 Core Console (AutoLISP probe, read-only)"},
            "status": doc_status.value,
            "stage_status": {k: v.status.value for k, v in d.stages.items()},
            "cad_fact": {
                "header": d.facts.header if d.facts else {},
                "layers": d.facts.layers if d.facts else [],
                "text_styles": d.facts.styles if d.facts else [],
                "layouts": fx.layouts if fx else [],
                "blocks": [{k: v for k, v in b.items()} for b in (fx.blocks if fx else [])],
                "entity_counts_by_layout": {lay: (fx.type_counts(lay) if fx else {})
                                            for lay in ([l["name"] for l in fx.layouts] if fx else [])},
                "xref_definitions": xdefs,
            },
            "derived": {
                "extraction_stats": ex.stats if ex else None,
                "model_content_core_bbox": d.data.get("model_core"),
                "dxf": d.data.get("dxf_read"),
                "text_quality": d.data.get("text_quality"),
            },
            "ai_inference": {
                "title_block": d.data.get("title_block"),
                "classification": d.data.get("inference"),
                "rule": "AI_INFERENCE values are never CAD facts; check evidence before use",
            },
            "units": {k: v for k, v in (d.data.get("units") or {"unit": "unknown", "confidence": 0.0,
                                                                  "evidence": [], "conflicts": []}).items()},
            "chunks": d.data.get("chunk_refs", []),
            "outputs": {
                "dxf": str(d.dxf_path.relative_to(self.out)) if d.dxf_path and self._inside(d.dxf_path, self.out) else None,
                "texts": f"04_TEXT/{d.slug}/texts.json" if ex else None,
                "quantities": f"05_GEOMETRY/{d.slug}/quantities.json" if ex else None,
                "spatial_index": f"07_SPATIAL_INDEX/{d.slug}" if ex else None,
                "pdf": pdf.get("plots", []),
                "qa_dir": f"08_QA/{d.slug}",
            },
            "completeness": comp,
            "findings": findings,
        }
        d.data["doc_status"] = doc_status
        write_json(self.dirs["03_JSON"] / d.slug / "drawing.json", doc)
        self.db.execute("UPDATE drawings SET status=?, units=?, units_confidence=?, layer_count=?, "
                        "model_entity_count=?, layout_count=?, text_count=?, block_count=?, dxf_path=?, "
                        "json_path=?, pdf_dir=?, last_stage=?, updated_utc=? WHERE file_id=?",
                        (doc_status.value, (d.data.get("units") or {}).get("unit"),
                         (d.data.get("units") or {}).get("confidence"), dwg_layers,
                         len([e for e in d.facts.entities if e["layout"] == "Model"]) if d.facts else None,
                         len(d.facts.layouts) if d.facts else None, len(ex.texts) if ex else None,
                         len(fx.blocks) if fx else None, str(d.dxf_path) if d.dxf_path else None,
                         str(self.dirs["03_JSON"] / d.slug / "drawing.json"), str(self.dirs["02_PDF"] / d.slug),
                         "json", time.time(), d.file_id))

    def _project_graph(self) -> None:
        nodes, edges = [], []
        nid = set()

        def node(i, kind, **kw):
            if i not in nid:
                nid.add(i)
                nodes.append({"id": i, "kind": kind, **kw})
        for d in self.drawings.values():
            node(d.file_id, "drawing", rel_path=d.rel_path, slug=d.slug)
            disc = (d.data.get("inference") or {}).get("disciplines") or []
            if disc:
                dn = f"DISC:{disc[0]['category']}"
                node(dn, "discipline", name=disc[0]["category"])
                edges.append({"source": d.file_id, "target": dn, "relation": "drawing_to_discipline",
                              "confidence": disc[0]["confidence"], "kind": "AI_INFERENCE"})
            fx = d.data.get("dxf_facts")
            for l in (fx.layouts if fx else []):
                ln = f"{d.file_id}:LAYOUT:{l['name']}"
                node(ln, "layout", name=l["name"])
                edges.append({"source": d.file_id, "target": ln, "relation": "drawing_to_layout"})
            if d.dxf_path:
                dn = f"{d.file_id}:DXF"
                node(dn, "dxf", path=str(d.dxf_path.relative_to(self.out)) if self._inside(d.dxf_path, self.out) else str(d.dxf_path))
                edges.append({"source": d.file_id, "target": dn, "relation": "drawing_to_dxf"})
            for p in (d.data.get("pdf") or {}).get("plots", []):
                if p.get("pdf"):
                    pn = f"{d.file_id}:PDF:{p['plan']['out_name']}"
                    node(pn, "pdf", path=p["pdf"], layout=p["layout"])
                    edges.append({"source": d.file_id, "target": pn, "relation": "drawing_to_pdf"})
            for t in (d.data.get("extraction").texts if d.data.get("extraction") else []):
                import re as _re
                for m in _re.finditer(r"\b(DETAIL|SECTION|SEC\.?)\s*([A-Z0-9]+)\s*/\s*([A-Z]{1,2}-?\d{2,4})", t["clean_text"], _re.I):
                    kind = "detail" if m.group(1).upper().startswith("DET") else "section"
                    tn = f"REF:{m.group(3).upper()}"
                    node(tn, "drawing_reference", sheet=m.group(3).upper())
                    edges.append({"source": d.file_id, "target": tn, "relation": f"drawing_to_{kind}",
                                  "label": m.group(0), "kind": "AI_INFERENCE",
                                  "evidence": {"handle": t["source"]["handle"]}})
        if self.xref:
            for a, b in self.xref.graph.edges:
                if b not in nid:
                    node(b, "missing_drawing", name=self.xref.graph.nodes[b].get("label"))
                edges.append({"source": a, "target": b, "relation": "drawing_to_xref",
                              **{k: v for k, v in self.xref.graph.edges[a, b].items()}})
        for g in self.revisions["groups"]:
            gn = f"REVGROUP:{g['group']}"
            node(gn, "revision_group", name=g["group"], contradictions=g["contradictions"])
            for m in g["members"]:
                edges.append({"source": m["drawing_id"], "target": gn, "relation": "drawing_to_revision",
                              "filename_revision": m["filename_revision"],
                              "titleblock_revision": m["titleblock_revision"]})
        write_json(self.dirs["00_MANIFEST"] / "project_graph.json",
                   {"schema_version": "1.0", "kind": "project_graph", "nodes": nodes, "edges": edges})
        write_json(self.dirs["00_MANIFEST"] / "revisions.json", self.revisions)

    # ------------------------------------------------------ gates 9-10
    def finalize(self) -> dict:
        from .qa import cross_format, final_acceptance, sample_validation
        from .reports import write_reports
        qa = self.gate("cross_format_consistency", "QA")
        if self.gates["autocad_environment"].status.is_terminal_ok:
            cf = cross_format(self)
            for c in cf["checks"]:
                qa.add(Check(c["name"], StageStatus[c["status"]], c["expected"], c["found"], c.get("detail", "")))
            self.cross = cf
            self.samples = sample_validation(self)
            for s in self.samples["samples"]:
                qa.add(Check(f"sample_{s['role']}", StageStatus[s["status"]], "deep comparison passes",
                             s["status"], s["drawing"]))
            write_json(self.dirs["08_QA"] / "cross_format.json", cf)
            write_json(self.dirs["08_QA"] / "sample_validation.json", self.samples)
        else:
            self.cross, self.samples = {"checks": [], "by_drawing": {}}, {"samples": []}
            qa.add(Check("cross_format", StageStatus.FAILED, "AutoCAD verified", "not available"))
        self.close_gate(qa, "QA", per_drawing=True)
        fin = self.gate("final_ai_package", "Final Verification")
        acc = final_acceptance(self)
        for c in acc["checks"]:
            fin.add(Check(c["name"], StageStatus[c["status"]], c.get("expected"), c.get("found"), c.get("detail", "")))
        self.acceptance = acc
        self.close_gate(fin, "Final Verification")
        summary = write_reports(self)
        self.emit(type="done", summary=summary)
        log.info("=== done: %s", summary.get("verdict"))
        return summary
