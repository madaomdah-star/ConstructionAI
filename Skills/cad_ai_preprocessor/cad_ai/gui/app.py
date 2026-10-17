"""PHASE 15 - CAD AI PREPROCESSOR desktop GUI (PySide6).

SELECT PROJECT FOLDER / SELECT DWG FILES -> ANALYZE & PREPARE FOR AI.
The pipeline runs in a worker thread; every stage and drawing status is
shown live.  Nothing here decides a status - it only displays what the
pipeline's quality gates report.
"""
from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, QSortFilterProxyModel, Qt, QThread, Signal, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame,
                               QGridLayout, QHBoxLayout, QHeaderView, QLabel, QMainWindow,
                               QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QSplitter,
                               QTableView, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from ..pipeline import GUI_STAGES, Config, Pipeline

APP_TITLE = "CAD AI PREPROCESSOR"
STATE_COLORS = {"Pending": "#8a8a85", "Running": "#2f6fb5", "Verified": "#1f7a3f", "Warning": "#9a6700",
                "Incomplete": "#b4541a", "Failed": "#b42318"}
STATUS_TO_GUI = {"VERIFIED": "Verified", "VERIFIED_WITH_WARNINGS": "Warning", "REQUIRES_REVIEW": "Warning",
                 "INCOMPLETE": "Incomplete", "FAILED": "Failed", "PENDING": "Pending", "RUNNING": "Running"}
TABLE_COLS = ["Drawing", "DWG", "XREF", "DXF", "PDF", "JSON", "Geometry", "Text", "QA", "Overall Status",
              "Errors", "Warnings", "Missing XREF"]
RANK = {"Verified": 0, "Warning": 1, "Incomplete": 2, "Failed": 3, "Running": 4, "Pending": 5}
SORT_KEYS = {"Errors (most first)": ("Errors", Qt.DescendingOrder),
             "Warnings (most first)": ("Warnings", Qt.DescendingOrder),
             "Missing XREF (most first)": ("Missing XREF", Qt.DescendingOrder),
             "Incomplete / failed first": ("Overall Status", Qt.DescendingOrder),
             "Verified first": ("Overall Status", Qt.AscendingOrder),
             "Drawing name": ("Drawing", Qt.AscendingOrder)}


class PipelineWorker(QObject):
    event = Signal(dict)
    finished = Signal(dict)
    failed = Signal(str)

    def __init__(self, cfg: Config):
        super().__init__()
        self.cfg = cfg
        self._cancel = False

    def run(self) -> None:
        try:
            res = Pipeline(self.cfg, progress=self.event.emit, cancel=lambda: self._cancel).run()
            self.finished.emit(res)
        except Exception:
            self.failed.emit(traceback.format_exc())


class SelfTestWorker(QObject):
    line = Signal(dict)
    finished = Signal(dict)
    failed = Signal(str)

    def __init__(self, out_dir: Path):
        super().__init__()
        self.out_dir = out_dir

    def run(self) -> None:
        try:
            from ..selftest import run_selftest
            rep = run_selftest(self.out_dir, on_result=self.line.emit)
            self.finished.emit(rep)
        except Exception:
            self.failed.emit(traceback.format_exc())


class StageBadge(QFrame):
    def __init__(self, name: str):
        super().__init__()
        self.setFrameShape(QFrame.StyledPanel)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        self.name = QLabel(name)
        self.name.setAlignment(Qt.AlignCenter)
        f = self.name.font()
        f.setBold(True)
        self.name.setFont(f)
        self.state = QLabel("Pending")
        self.state.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.name)
        lay.addWidget(self.state)
        self.set("Pending")

    def set(self, state: str, tip: str = "") -> None:
        c = STATE_COLORS.get(state, "#8a8a85")
        self.state.setText(state)
        self.setStyleSheet(f"StageBadge{{border:2px solid {c};border-radius:6px}} QLabel{{color:{c}}}")
        self.setToolTip(tip)


class SortProxy(QSortFilterProxyModel):
    def lessThan(self, a, b):
        va, vb = a.data(Qt.UserRole), b.data(Qt.UserRole)
        if va is not None and vb is not None:
            return va < vb
        return super().lessThan(a, b)


class FindingsDialog(QDialog):
    def __init__(self, parent, out_dir: Path):
        super().__init__(parent)
        self.setWindowTitle("Review warnings and errors")
        self.resize(1100, 650)
        lay = QVBoxLayout(self)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Severity", "Code", "Message"])
        self.tree.header().setSectionResizeMode(2, QHeaderView.Stretch)
        lay.addWidget(self.tree)
        sev_rank = {"CRITICAL": 0, "ERROR": 1, "WARNING": 2, "INFO": 3}
        items = []
        for p in sorted((out_dir / "03_JSON").glob("*/drawing.json")):
            doc = json.loads(p.read_text(encoding="utf-8"))
            for f in doc.get("findings", []):
                items.append((doc["source"]["rel_path"], f))
        for rel, f in sorted(items, key=lambda x: (sev_rank.get(x[1]["severity"], 9), x[0])):
            if f["severity"] == "INFO":
                continue
            it = QTreeWidgetItem([f["severity"], f["code"], f"{rel}: {f['message']}"])
            it.setForeground(0, QColor(STATE_COLORS["Failed" if f["severity"] in ("ERROR", "CRITICAL") else "Warning"]))
            for k, lab in (("expected", "Expected"), ("found", "Found"), ("why_it_matters", "Why it matters")):
                QTreeWidgetItem(it, ["", lab, str(f.get(k))])
            QTreeWidgetItem(it, ["", "Affected", json.dumps(f.get("affected"), ensure_ascii=False)])
            QTreeWidgetItem(it, ["", "Review", f"requires review: {f['requires_review']} · auto-resolvable: "
                                               f"{f['auto_resolvable']} · affects AI reliability: "
                                               f"{f['affects_ai_reliability']}"])
            self.tree.addTopLevelItem(it)
        btn = QPushButton("Close")
        btn.clicked.connect(self.accept)
        lay.addWidget(btn, alignment=Qt.AlignRight)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.resize(1360, 860)
        self.root: Path | None = None
        self.files: list[Path] | None = None
        self.out_dir: Path | None = None
        self.thread: QThread | None = None
        self.rows: dict[str, int] = {}
        self.last_result: dict | None = None

        central = QWidget()
        self.setCentralWidget(central)
        v = QVBoxLayout(central)
        title = QLabel(APP_TITLE)
        tf = QFont()
        tf.setPointSize(16)
        tf.setBold(True)
        title.setFont(tf)
        v.addWidget(title)
        self.sel_label = QLabel("No project selected")
        self.sel_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.sel_label)

        bar = QHBoxLayout()
        self.btn_folder = QPushButton("SELECT PROJECT FOLDER")
        self.btn_files = QPushButton("SELECT DWG FILES")
        self.btn_self = QPushButton("RUN SELF TEST")
        self.btn_run = QPushButton("ANALYZE && PREPARE FOR AI")
        self.btn_run.setEnabled(False)
        self.btn_run.setStyleSheet("QPushButton{font-weight:bold;padding:8px 18px}")
        for b in (self.btn_folder, self.btn_files, self.btn_self, self.btn_run):
            b.setMinimumHeight(36)
            bar.addWidget(b)
        bar.addStretch(1)
        bar.addWidget(QLabel("AutoCAD workers"))
        self.workers = QSpinBox()
        self.workers.setRange(1, 8)
        self.workers.setValue(2)
        self.workers.setToolTip("parallel AutoCAD Core Console processes (conservative default: 2)")
        bar.addWidget(self.workers)
        self.chk_pdf = QCheckBox("PDF + previews")
        self.chk_pdf.setChecked(True)
        bar.addWidget(self.chk_pdf)
        v.addLayout(bar)

        stages = QGridLayout()
        self.badges: dict[str, StageBadge] = {}
        for i, s in enumerate(GUI_STAGES):
            b = StageBadge(s)
            self.badges[s] = b
            stages.addWidget(b, 0, i)
        v.addLayout(stages)

        tabs = QTabWidget()
        v.addWidget(tabs, 1)
        # review tab
        review = QWidget()
        rv = QVBoxLayout(review)
        sortbar = QHBoxLayout()
        sortbar.addWidget(QLabel("Sort by"))
        self.sort_combo = QComboBox()
        self.sort_combo.addItems(list(SORT_KEYS))
        sortbar.addWidget(self.sort_combo)
        sortbar.addStretch(1)
        rv.addLayout(sortbar)
        self.model = QStandardItemModel(0, len(TABLE_COLS))
        self.model.setHorizontalHeaderLabels(TABLE_COLS)
        self.proxy = SortProxy()
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableView.SelectRows)
        rv.addWidget(self.table)
        tabs.addTab(review, "Drawing review")
        # dashboard tab
        dash = QWidget()
        dv = QVBoxLayout(dash)
        self.verdict = QLabel("Not run yet")
        vf = QFont()
        vf.setPointSize(14)
        vf.setBold(True)
        self.verdict.setFont(vf)
        dv.addWidget(self.verdict)
        grid = QGridLayout()
        self.tiles: dict[str, QLabel] = {}
        tiles = [("total_drawings", "Total drawings"), ("verified", "Verified drawings"),
                 ("warnings", "Warnings"), ("incomplete", "Incomplete drawings"), ("failed", "Failed drawings"),
                 ("missing_xrefs", "Missing XREFs"), ("unsupported_entities", "Unsupported entities"),
                 ("unreadable_texts", "Unreadable texts"), ("unit_conflicts", "Unit conflicts"),
                 ("revision_conflicts", "Revision conflicts")]
        for i, (k, lab) in enumerate(tiles):
            box = QFrame()
            box.setFrameShape(QFrame.StyledPanel)
            bl = QVBoxLayout(box)
            val = QLabel("-")
            val.setFont(vf)
            bl.addWidget(val)
            bl.addWidget(QLabel(lab))
            self.tiles[k] = val
            grid.addWidget(box, i // 5, i % 5)
        dv.addLayout(grid)
        self.reasons = QPlainTextEdit()
        self.reasons.setReadOnly(True)
        dv.addWidget(QLabel("Exact reasons / acceptance results"))
        dv.addWidget(self.reasons, 1)
        acts = QHBoxLayout()
        self.btn_report = QPushButton("OPEN REPORT")
        self.btn_output = QPushButton("OPEN OUTPUT")
        self.btn_retry = QPushButton("RETRY FAILED")
        self.btn_review = QPushButton("REVIEW WARNINGS")
        for b in (self.btn_report, self.btn_output, self.btn_retry, self.btn_review):
            b.setEnabled(False)
            b.setMinimumHeight(34)
            acts.addWidget(b)
        acts.addStretch(1)
        dv.addLayout(acts)
        tabs.addTab(dash, "Final dashboard")
        # log tab
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(20000)
        tabs.addTab(self.log, "Log")
        self.tabs = tabs

        self.btn_folder.clicked.connect(self.pick_folder)
        self.btn_files.clicked.connect(self.pick_files)
        self.btn_run.clicked.connect(lambda: self.start(retry=False))
        self.btn_self.clicked.connect(self.selftest)
        self.btn_report.clicked.connect(lambda: self._open(self.out_dir / "00_MANIFEST" / "processing_report.html"))
        self.btn_output.clicked.connect(lambda: self._open(self.out_dir))
        self.btn_retry.clicked.connect(lambda: self.start(retry=True))
        self.btn_review.clicked.connect(lambda: FindingsDialog(self, self.out_dir).exec())
        self.sort_combo.currentTextChanged.connect(self.apply_sort)

    # ------------------------------------------------------------ selection
    def pick_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Select project folder")
        if d:
            self.set_selection(Path(d), None)

    def pick_files(self) -> None:
        fs, _ = QFileDialog.getOpenFileNames(self, "Select DWG/DXF files", "", "Drawings (*.dwg *.dxf)")
        if not fs:
            return
        files = [Path(f) for f in fs]
        common = Path(os.path.commonpath([str(f.parent) for f in files]))
        root = QFileDialog.getExistingDirectory(
            self, "Project root (used to resolve XREFs) - Cancel keeps the common folder", str(common))
        self.set_selection(Path(root) if root else common, files)

    def set_selection(self, root: Path, files: list[Path] | None) -> None:
        self.root, self.files = root, files
        self.out_dir = root.parent / f"{root.name}_AI_PROJECT"
        what = f"{len(files)} selected drawing(s)" if files else "all drawings in the folder"
        self.sel_label.setText(f"Project: {root}   ·   {what}   ·   output: {self.out_dir} "
                               "(sources are never modified)")
        self.btn_run.setEnabled(True)

    # ------------------------------------------------------------ running
    def _busy(self, busy: bool) -> None:
        for b in (self.btn_folder, self.btn_files, self.btn_self, self.btn_run, self.btn_retry):
            b.setEnabled(not busy and (b is not self.btn_run or self.root is not None)
                         and (b is not self.btn_retry or self.last_result is not None))

    def start(self, retry: bool) -> None:
        if self.root is None:
            return
        if not retry:
            self.model.removeRows(0, self.model.rowCount())
            self.rows.clear()
        for b in self.badges.values():
            b.set("Pending")
        cfg = Config(project_root=self.root, selected_files=self.files, output_dir=self.out_dir,
                     workers=self.workers.value(), make_pdf=self.chk_pdf.isChecked(),
                     previews=self.chk_pdf.isChecked(), resume=True)
        self.logline(("RETRY FAILED: verified unchanged drawings are reused from checkpoints"
                      if retry else "ANALYZE & PREPARE FOR AI") + f" - {self.root}")
        self._run_worker(PipelineWorker(cfg), self.on_done)

    def _run_worker(self, worker, done) -> None:
        self._busy(True)
        self.thread = QThread()
        self.worker = worker
        worker.moveToThread(self.thread)
        self.thread.started.connect(worker.run)
        if hasattr(worker, "event"):
            worker.event.connect(self.on_event)
        if hasattr(worker, "line"):
            worker.line.connect(self.on_selftest_line)
        worker.finished.connect(done)
        worker.failed.connect(self.on_failed)
        worker.finished.connect(self.thread.quit)
        worker.failed.connect(self.thread.quit)
        self.thread.start()

    def selftest(self) -> None:
        self.tabs.setCurrentWidget(self.log)
        self.logline("RUN SELF TEST ...")
        out = (self.out_dir or Path.home() / "CAD_AI_PREPROCESSOR") / "selftest"
        self._run_worker(SelfTestWorker(out), self.on_selftest_done)

    def on_selftest_line(self, r: dict) -> None:
        self.logline(f"{r['test'] + ' ':.<22} {r['result']}   {r['detail']}")

    def on_selftest_done(self, rep: dict) -> None:
        self._busy(False)
        self.logline(f"SYSTEM STATUS: {rep['system_status']}   ({rep.get('report', '')})")
        (QMessageBox.information if rep["system_status"] == "READY" else QMessageBox.warning)(
            self, "Self test", f"SYSTEM STATUS: {rep['system_status']}\n\n" + "\n".join(
                f"{r['test']}: {r['result']}" for r in rep["results"]))

    def on_failed(self, tb: str) -> None:
        self._busy(False)
        self.logline("UNHANDLED ERROR - full technical detail:\n" + tb)
        QMessageBox.critical(self, "Processing stopped",
                             "Processing stopped because of an internal error. The technical details are "
                             "in the Log tab and in 10_LOGS/pipeline.log.")

    # ------------------------------------------------------------ events
    def logline(self, s: str) -> None:
        self.log.appendPlainText(s)

    def _row(self, file_id: str, rel: str) -> int:
        if file_id in self.rows:
            return self.rows[file_id]
        items = []
        for c in TABLE_COLS:
            it = QStandardItem(rel if c == "Drawing" else ("Pending" if c not in ("Errors", "Warnings", "Missing XREF") else "0"))
            it.setEditable(False)
            if c == "Drawing":
                it.setData(rel.lower(), Qt.UserRole)
            elif c in ("Errors", "Warnings", "Missing XREF"):
                it.setData(0, Qt.UserRole)
            else:
                it.setData(RANK["Pending"], Qt.UserRole)
            items.append(it)
        self.model.appendRow(items)
        self.rows[file_id] = self.model.rowCount() - 1
        return self.rows[file_id]

    def _set_cell(self, r: int, col: str, state: str) -> None:
        it = self.model.item(r, TABLE_COLS.index(col))
        it.setText(state)
        it.setForeground(QColor(STATE_COLORS.get(state, "#444")))
        it.setData(RANK.get(state, 9), Qt.UserRole)

    def on_event(self, ev: dict) -> None:
        t = ev.get("type")
        if t == "stage":
            self.badges.get(ev["stage"], StageBadge("?")).set(ev["status"], ev.get("detail", ""))
            self.logline(f"[{ev['stage']}] {ev['status']}" + (f" - {ev['detail']}" if ev.get("detail") else ""))
        elif t == "drawings":
            for d in ev["drawings"]:
                self._row(d["file_id"], d["rel_path"])
        elif t == "drawing":
            r = self._row(ev["file_id"], ev["rel_path"])
            if ev.get("column") and ev.get("status"):
                self._set_cell(r, ev["column"], ev["status"])
            for col, st in (ev.get("columns") or {}).items():
                self._set_cell(r, col, st)
            if ev.get("progress"):
                i, n, what = ev["progress"]
                self.statusBar().showMessage(f"{what}: {i}/{n}  {ev['rel_path']}")
        elif t == "done":
            pass

    def on_done(self, res: dict) -> None:
        self.last_result = res
        self._busy(False)
        for row in res["rows"]:
            r = self._row(row["file_id"], row["drawing"])
            for col in ("DWG", "XREF", "DXF", "PDF", "JSON", "Geometry", "Text", "QA"):
                self._set_cell(r, col, STATUS_TO_GUI.get(row[col], row[col]))
            self._set_cell(r, "Overall Status", STATUS_TO_GUI.get(row["overall"], row["overall"]))
            for col, key in (("Errors", "errors"), ("Warnings", "warnings"), ("Missing XREF", "missing_xrefs")):
                it = self.model.item(r, TABLE_COLS.index(col))
                it.setText(str(row[key]))
                it.setData(row[key], Qt.UserRole)
        d = res["dashboard"]
        for k, lab in self.tiles.items():
            lab.setText(str(d.get(k, "-")))
        ok = res["verdict"].startswith("PROJECT READY")
        self.verdict.setText(res["verdict"])
        self.verdict.setStyleSheet(f"color:{STATE_COLORS['Verified' if ok else 'Warning']}")
        try:
            acc = json.loads((self.out_dir / "00_MANIFEST" / "final_acceptance.json").read_text(encoding="utf-8"))
            lines = [f"{c['status']:<16} {c['name']}  (expected {c['expected']}, found {c['found']}) {c['detail']}"
                     for c in acc["checks"]]
            self.reasons.setPlainText("\n".join(acc["reasons"] or ["All acceptance checks passed."]) +
                                      "\n\n--- acceptance test ---\n" + "\n".join(lines))
        except Exception as exc:
            self.reasons.setPlainText(f"could not read acceptance results: {exc!r}")
        for b in (self.btn_report, self.btn_output, self.btn_review, self.btn_retry):
            b.setEnabled(True)
        self.apply_sort(self.sort_combo.currentText())
        self.tabs.setCurrentIndex(1)
        self.logline(f"DONE: {res['verdict']}  report: {res['report']}")

    def apply_sort(self, label: str) -> None:
        col, order = SORT_KEYS.get(label, ("Drawing", Qt.AscendingOrder))
        self.table.sortByColumn(TABLE_COLS.index(col), order)

    def _open(self, p: Path) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))


DARK_STATE_COLORS = {"Pending": "#a3a29b", "Running": "#79b8ff", "Verified": "#5cc184", "Warning": "#e3b341",
                     "Incomplete": "#f0883e", "Failed": "#ff7b72"}


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(APP_TITLE)
    if app.palette().window().color().lightness() < 128:      # dark system theme
        STATE_COLORS.update(DARK_STATE_COLORS)
    w = MainWindow()
    w.show()
    if "--smoke-screenshot" in sys.argv:
        # packaging verification: build the window, save a screenshot, exit
        target = sys.argv[sys.argv.index("--smoke-screenshot") + 1]
        app.processEvents()
        ok = w.grab().save(target)
        return 0 if ok else 3
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
