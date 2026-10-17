"""PHASE 2/3 - Recursive project discovery, inventory and scan validation.

Original files are READ-ONLY authoritative sources: the scanner only ever
reads bytes to hash them; it never opens a source for writing.
"""
from __future__ import annotations

import hashlib
import os
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .statuses import StageStatus
from .db import Database

HASH_CHUNK = 1024 * 1024

FILE_CATEGORIES: dict[str, str] = {
    ".dwg": "dwg", ".dxf": "dxf", ".dwt": "dwt",
    ".pdf": "pdf", ".ifc": "ifc", ".rvt": "rvt",
    ".ctb": "plot_style_ctb", ".stb": "plot_style_stb", ".pc3": "pc3",
    ".shx": "shx_font", ".ttf": "ttf_font", ".otf": "ttf_font",
    ".csv": "csv", ".xls": "spreadsheet", ".xlsx": "spreadsheet",
    ".png": "image", ".jpg": "image", ".jpeg": "image", ".tif": "image",
    ".tiff": "image", ".bmp": "image", ".gif": "image",
    ".rcp": "point_cloud", ".rcs": "point_cloud", ".las": "point_cloud",
    ".laz": "point_cloud", ".e57": "point_cloud", ".ply": "point_cloud",
    ".doc": "office_document", ".docx": "office_document", ".ppt": "office_document",
    ".pptx": "office_document", ".rtf": "office_document",
    ".lsp": "lisp", ".scr": "script", ".json": "json", ".md": "doc",
    ".txt": "doc", ".bak": "backup", ".sv$": "autosave", ".dwl": "lock",
    ".dwl2": "lock",
}


def category_of(path: Path) -> str:
    return FILE_CATEGORIES.get(path.suffix.lower(), "other")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(HASH_CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def file_id_for(rel_path: str) -> str:
    """Path-based stable ID: survives content edits, distinguishes same-name
    files in different folders."""
    return "F" + hashlib.sha256(rel_path.replace("\\", "/").lower()
                                .encode("utf-8")).hexdigest()[:12]


@dataclass
class FileRecord:
    file_id: str
    filename: str
    full_path: str
    rel_path: str
    ext: str
    category: str
    size_bytes: int | None
    created_utc: float | None
    modified_utc: float | None
    sha256: str | None
    access_status: str          # OK / ACCESS_DENIED / GONE / HASH_ERROR / TOO_LARGE
    scan_error: str | None = None

    def db_row(self, project_id: str) -> tuple:
        return (self.file_id, project_id, self.filename, self.full_path,
                self.rel_path, self.ext, self.category, self.size_bytes,
                self.created_utc, self.modified_utc, self.sha256,
                self.access_status, self.scan_error)

    def to_dict(self) -> dict:
        d = self.__dict__.copy()
        return d


@dataclass
class DuplicateReport:
    identical_content: list[list[str]] = field(default_factory=list)   # groups of rel paths
    same_name_diff_content: list[list[str]] = field(default_factory=list)
    duplicate_files: list[list[str]] = field(default_factory=list)      # same content (any name)

    def to_dict(self) -> dict:
        return {
            "identical_content_different_names": self.identical_content,
            "same_name_different_content": self.same_name_diff_content,
            "duplicate_files": self.duplicate_files,
        }


@dataclass
class ScanValidation:
    discovered_total: int
    indexed_total: int
    by_category: dict[str, dict[str, int]]  # category -> {discovered, indexed, difference}
    matched: bool
    attempts: int
    detail: str = ""

    def to_dict(self) -> dict:
        return {
            "discovered_total": self.discovered_total,
            "indexed_total": self.indexed_total,
            "matched": self.matched,
            "attempts": self.attempts,
            "by_category": self.by_category,
            "detail": self.detail,
        }


@dataclass
class ScanReport:
    project_id: str
    root: str
    generated_at: str
    status: StageStatus
    records: list[FileRecord]
    duplicates: DuplicateReport
    validation: ScanValidation
    walk_errors: list[str]

    def to_dict(self) -> dict:
        return {
            "project_id": self.project_id,
            "root": self.root,
            "generated_at": self.generated_at,
            "status": self.status.value,
            "inventory": [r.to_dict() for r in self.records],
            "duplicates": self.duplicates.to_dict(),
            "validation": self.validation.to_dict(),
            "walk_errors": self.walk_errors,
        }


def _enumerate(root: Path, exclude: list[Path] | None = None) -> tuple[list[Path], list[str]]:
    """Recursively enumerate all files; errors are collected, never raised.

    ``exclude`` directories (the tool's own output folder) are pruned; the
    exclusion is reported by the caller, never silent."""
    paths: list[Path] = []
    errors: list[str] = []
    excl = {os.path.normcase(str(Path(e).resolve())) for e in exclude or []}

    def onerror(exc: OSError) -> None:
        errors.append(f"{exc.filename}: {exc.strerror or exc}")

    root = Path(root)
    for dirpath, dirnames, filenames in os.walk(root, onerror=onerror):
        dirnames[:] = [dn for dn in dirnames
                       if os.path.normcase(str((Path(dirpath) / dn).resolve())) not in excl]
        for name in filenames:
            paths.append(Path(dirpath) / name)
    return paths, errors


def _index_file(root: Path, path: Path, hash_bytes: bool) -> FileRecord:
    rel = str(path.relative_to(root))
    fid = file_id_for(rel)
    rec = FileRecord(
        file_id=fid, filename=path.name, full_path=str(path), rel_path=rel,
        ext=path.suffix.lower(), category=category_of(path),
        size_bytes=None, created_utc=None, modified_utc=None, sha256=None,
        access_status="OK",
    )
    try:
        st = path.stat()
        rec.size_bytes = st.st_size
        rec.created_utc = st.st_ctime
        rec.modified_utc = st.st_mtime
    except FileNotFoundError:
        rec.access_status = "GONE"
        rec.scan_error = "file vanished during scan"
        return rec
    except PermissionError as exc:
        rec.access_status = "ACCESS_DENIED"
        rec.scan_error = str(exc)
        return rec
    except OSError as exc:
        rec.access_status = "ACCESS_DENIED"
        rec.scan_error = repr(exc)
        return rec
    if hash_bytes:
        try:
            rec.sha256 = sha256_file(path)
        except PermissionError as exc:
            rec.access_status = "HASH_ERROR"
            rec.scan_error = str(exc)
        except OSError as exc:
            rec.access_status = "HASH_ERROR"
            rec.scan_error = repr(exc)
    return rec


def _detect_duplicates(records: list[FileRecord]) -> DuplicateReport:
    rep = DuplicateReport()
    by_hash: dict[str, list[FileRecord]] = defaultdict(list)
    by_name: dict[str, list[FileRecord]] = defaultdict(list)
    for r in records:
        if r.sha256:
            by_hash[r.sha256].append(r)
        by_name[r.filename.lower()].append(r)
    for h, group in by_hash.items():
        if len(group) > 1:
            rels = sorted(r.rel_path for r in group)
            rep.duplicate_files.append(rels)
            names = {r.filename.lower() for r in group}
            if len(names) > 1:
                rep.identical_content.append(rels)
    for name, group in by_name.items():
        hashes = {r.sha256 for r in group if r.sha256}
        if len(hashes) > 1:
            rep.same_name_diff_content.append(sorted(r.rel_path for r in group))
    return rep


def scan_project(root: Path | str, db: Database | None = None,
                 project_id: str | None = None,
                 hash_bytes: bool = True,
                 max_attempts: int = 2,
                 exclude_dirs: list[Path] | None = None) -> ScanReport:
    """Scan ``root`` and validate discovered == indexed.

    QUALITY GATE 1: if counts do not match after re-enumeration attempts,
    the gate is not VERIFIED.
    """
    root = Path(root).resolve()
    if not root.is_dir():
        raise NotADirectoryError(f"project root is not a directory: {root}")
    project_id = project_id or ("P" + uuid.uuid4().hex[:10])

    attempt = 0
    records: list[FileRecord] = []
    discovered_paths: list[Path] = []
    walk_errors: list[str] = []
    matched = False
    detail = ""

    while attempt < max_attempts:
        attempt += 1
        discovered_paths, walk_errors = _enumerate(root, exclude_dirs)
        records = []
        seen_paths: set[str] = set()
        for p in discovered_paths:
            rec = _index_file(root, p, hash_bytes)
            records.append(rec)
            seen_paths.add(str(p).lower())

        discovered_total = len(discovered_paths)
        indexed_total = len(records)
        if discovered_total == indexed_total:
            # second enumeration to make sure nothing changed mid-scan
            verify_paths, verify_errors = _enumerate(root, exclude_dirs)
            verify_set = {str(p).lower() for p in verify_paths}
            if verify_set == seen_paths:
                matched = True
                detail = "second enumeration identical to first"
                walk_errors = sorted(set(walk_errors) | set(verify_errors))
                break
            detail = "file set changed during scan; retrying"
        else:
            detail = "enumeration/index count mismatch; retrying"

    # per-category reconciliation
    by_cat: dict[str, dict[str, int]] = {}
    for p in discovered_paths:
        cat = category_of(p)
        by_cat.setdefault(cat, {"discovered": 0, "indexed": 0, "difference": 0})
        by_cat[cat]["discovered"] += 1
    for r in records:
        by_cat.setdefault(r.category, {"discovered": 0, "indexed": 0, "difference": 0})
        by_cat[r.category]["indexed"] += 1
    for cat, d in by_cat.items():
        d["difference"] = d["discovered"] - d["indexed"]
        if d["difference"] != 0:
            matched = False

    duplicates = _detect_duplicates(records)
    unreadable = [r for r in records if r.access_status != "OK"]

    if not matched:
        status = StageStatus.REQUIRES_REVIEW
    elif unreadable or duplicates.same_name_diff_content:
        status = StageStatus.VERIFIED_WITH_WARNINGS
    else:
        status = StageStatus.VERIFIED

    validation = ScanValidation(
        discovered_total=len(discovered_paths), indexed_total=len(records),
        by_category=by_cat, matched=matched, attempts=attempt, detail=detail,
    )

    report = ScanReport(
        project_id=project_id, root=str(root),
        generated_at=datetime.now(timezone.utc).isoformat(),
        status=status, records=records, duplicates=duplicates,
        validation=validation, walk_errors=sorted(walk_errors),
    )

    if db is not None:
        db.upsert_project(project_id, root, status.value)
        db.insert_files([r.db_row(project_id) for r in records])
        db.add_validation(project_id, None, "project_discovery", "discovered_equals_indexed",
                          "VERIFIED" if matched else "REQUIRES_REVIEW",
                          f"discovered={validation.discovered_total} indexed={validation.indexed_total}",
                          validation.to_dict())
        for r in unreadable:
            db.add_finding("warnings", project_id, r.file_id, "project_discovery",
                           "WARNING", f"file not fully indexed: {r.rel_path}",
                           expected="readable file", found=r.access_status,
                           impact=f"scan error: {r.scan_error}", requires_review=True)
        for group in duplicates.duplicate_files:
            db.add_finding("warnings", project_id, None, "project_discovery",
                           "INFO", "duplicate content: " + " | ".join(group),
                           expected="unique content per file", found=f"{len(group)} copies",
                           impact="ambiguity when resolving references",
                           requires_review=False)

    return report
