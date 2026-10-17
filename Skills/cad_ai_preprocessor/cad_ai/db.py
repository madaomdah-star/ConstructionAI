"""SQLite processing-state database.

Geometry blobs are deliberately kept out of SQLite; only metadata,
statuses and relationships live here.  Heavy payloads go to JSON files.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    root_path TEXT NOT NULL,
    created_utc REAL NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS files (
    file_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id),
    filename TEXT NOT NULL,
    full_path TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    ext TEXT NOT NULL,
    category TEXT NOT NULL,
    size_bytes INTEGER,
    created_utc REAL,
    modified_utc REAL,
    sha256 TEXT,
    access_status TEXT NOT NULL,
    scan_error TEXT,
    UNIQUE (project_id, rel_path)
);
CREATE INDEX IF NOT EXISTS idx_files_hash ON files(sha256);
CREATE INDEX IF NOT EXISTS idx_files_category ON files(category);

CREATE TABLE IF NOT EXISTS drawings (
    file_id TEXT PRIMARY KEY REFERENCES files(file_id),
    status TEXT NOT NULL DEFAULT 'PENDING',
    units TEXT,
    units_confidence REAL,
    layer_count INTEGER,
    model_entity_count INTEGER,
    layout_count INTEGER,
    text_count INTEGER,
    block_count INTEGER,
    dxf_path TEXT,
    json_path TEXT,
    pdf_dir TEXT,
    last_stage TEXT,
    updated_utc REAL
);

CREATE TABLE IF NOT EXISTS xrefs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL,
    parent_file_id TEXT NOT NULL,
    xref_name TEXT NOT NULL,
    stored_path TEXT,
    resolved_path TEXT,
    child_file_id TEXT,
    status TEXT NOT NULL,            -- OK / MISSING / UNLOADED / CIRCULAR ...
    is_overlay INTEGER,
    nested_depth INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_xrefs_parent ON xrefs(parent_file_id);

CREATE TABLE IF NOT EXISTS xref_instances (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    xref_id INTEGER NOT NULL REFERENCES xrefs(id),
    host_file_id TEXT NOT NULL,
    handle TEXT,
    insert_x REAL, insert_y REAL, insert_z REAL,
    scale_x REAL, scale_y REAL, scale_z REAL,
    rotation_deg REAL,
    layer TEXT,
    space TEXT
);

CREATE TABLE IF NOT EXISTS layers (
    project_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    name TEXT NOT NULL,
    color TEXT,
    linetype TEXT,
    is_frozen INTEGER DEFAULT 0,
    is_off INTEGER DEFAULT 0,
    entity_count INTEGER DEFAULT 0,
    PRIMARY KEY (file_id, name)
);

CREATE TABLE IF NOT EXISTS blocks (
    project_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    name TEXT NOT NULL,
    entity_count INTEGER DEFAULT 0,
    attribute_count INTEGER DEFAULT 0,
    is_xref INTEGER DEFAULT 0,
    PRIMARY KEY (file_id, name)
);

CREATE TABLE IF NOT EXISTS layouts (
    project_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    name TEXT NOT NULL,
    tab_order INTEGER,
    entity_count INTEGER DEFAULT 0,
    pdf_path TEXT,
    PRIMARY KEY (file_id, name)
);

CREATE TABLE IF NOT EXISTS entities_metadata (
    file_id TEXT NOT NULL,
    handle TEXT NOT NULL,
    etype TEXT NOT NULL,
    layer TEXT,
    space TEXT,
    chunk_path TEXT,
    PRIMARY KEY (file_id, handle)
);
CREATE INDEX IF NOT EXISTS idx_entities_layer ON entities_metadata(file_id, layer);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL,
    file_id TEXT,
    stage TEXT NOT NULL,
    status TEXT NOT NULL,
    started_utc REAL,
    finished_utc REAL,
    detail TEXT
);

CREATE TABLE IF NOT EXISTS errors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL,
    file_id TEXT,
    stage TEXT,
    severity TEXT NOT NULL,
    message TEXT NOT NULL,
    expected TEXT,
    found TEXT,
    impact TEXT,
    requires_review INTEGER DEFAULT 0,
    created_utc REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS warnings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL,
    file_id TEXT,
    stage TEXT,
    severity TEXT NOT NULL,
    message TEXT NOT NULL,
    expected TEXT,
    found TEXT,
    impact TEXT,
    requires_review INTEGER DEFAULT 0,
    created_utc REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS validation_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL,
    file_id TEXT,
    stage TEXT NOT NULL,
    check_name TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT,
    evidence_json TEXT,
    created_utc REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS checkpoints (
    project_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    pipeline_version TEXT NOT NULL,
    status TEXT NOT NULL,
    finished_utc REAL NOT NULL,
    PRIMARY KEY (project_id, file_id, stage)
);
"""


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), timeout=120, check_same_thread=False)
        try:
            self.conn.execute("PRAGMA busy_timeout=120000")
            # WAL + NORMAL: durable across process crashes (what a checkpoint
            # needs) without an fsync on every commit, which dominated runtime
            # when 120k entity rows were inserted one transaction at a time
            self.conn.execute("PRAGMA synchronous=NORMAL")
        except Exception:
            pass
        self._lock = threading.Lock()
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    # -- generic helpers -------------------------------------------------
    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur

    def executemany(self, sql: str, rows: list[tuple]) -> None:
        if not rows:
            return
        with self._lock:
            self.conn.executemany(sql, rows)
            self.conn.commit()

    def query(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return list(self.conn.execute(sql, params))

    # -- convenience ------------------------------------------------------
    def upsert_project(self, project_id: str, root: Path, status: str) -> None:
        self.execute(
            "INSERT INTO projects(id, root_path, created_utc, status) VALUES(?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET root_path=excluded.root_path, status=excluded.status",
            (project_id, str(root), time.time(), status),
        )

    def insert_files(self, rows: list[tuple]) -> None:
        self.executemany(
            "INSERT INTO files(file_id, project_id, filename, full_path, rel_path, ext, "
            "category, size_bytes, created_utc, modified_utc, sha256, access_status, scan_error) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(file_id) DO UPDATE SET project_id=excluded.project_id, "
            "filename=excluded.filename, full_path=excluded.full_path, rel_path=excluded.rel_path, "
            "category=excluded.category, created_utc=excluded.created_utc, "
            "size_bytes=excluded.size_bytes, modified_utc=excluded.modified_utc, "
            "sha256=excluded.sha256, access_status=excluded.access_status, "
            "scan_error=excluded.scan_error",
            rows,
        )

    def add_finding(self, table: str, project_id: str, file_id: str | None,
                    stage: str, severity: str, message: str,
                    expected: str | None = None, found: str | None = None,
                    impact: str | None = None, requires_review: bool = False) -> None:
        assert table in ("errors", "warnings")
        self.execute(
            f"INSERT INTO {table}(project_id, file_id, stage, severity, message, expected, "
            "found, impact, requires_review, created_utc) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (project_id, file_id, stage, severity, message, expected, found, impact,
             int(requires_review), time.time()),
        )

    def add_validation(self, project_id: str, file_id: str | None, stage: str,
                       check_name: str, status: str, detail: str = "",
                       evidence: dict | None = None) -> None:
        self.execute(
            "INSERT INTO validation_results(project_id, file_id, stage, check_name, status, "
            "detail, evidence_json, created_utc) VALUES(?,?,?,?,?,?,?,?)",
            (project_id, file_id, stage, check_name, status, detail,
             json.dumps(evidence or {}, ensure_ascii=False), time.time()),
        )

    def checkpoint_done(self, project_id: str, file_id: str, stage: str,
                        source_sha256: str, pipeline_version: str, status: str) -> None:
        self.execute(
            "INSERT INTO checkpoints(project_id, file_id, stage, source_sha256, "
            "pipeline_version, status, finished_utc) VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(project_id, file_id, stage) DO UPDATE SET "
            "source_sha256=excluded.source_sha256, pipeline_version=excluded.pipeline_version, "
            "status=excluded.status, finished_utc=excluded.finished_utc",
            (project_id, file_id, stage, source_sha256, pipeline_version, status, time.time()),
        )

    def checkpoint_valid(self, project_id: str, file_id: str, stage: str,
                         source_sha256: str, pipeline_version: str) -> bool:
        rows = self.query(
            "SELECT status FROM checkpoints WHERE project_id=? AND file_id=? AND stage=? "
            "AND source_sha256=? AND pipeline_version=?",
            (project_id, file_id, stage, source_sha256, pipeline_version),
        )
        return bool(rows) and rows[0]["status"] in ("VERIFIED", "VERIFIED_WITH_WARNINGS")

    def close(self) -> None:
        self.conn.close()
