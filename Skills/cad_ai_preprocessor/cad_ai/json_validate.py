"""QUALITY GATE 8 - validate every JSON file of the AI package from disk."""
from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from .schemas import Chunk, DrawingDoc, ProjectGraph, TextsFile

JSON_DIRS = ["00_MANIFEST", "03_JSON", "04_TEXT", "05_GEOMETRY", "06_XREF", "08_QA"]


def _strict_load(path: Path):
    def bad_const(c):
        raise ValueError(f"non-standard JSON constant {c}")
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=bad_const)


def validate_package(out: Path, drawings: dict) -> dict:
    checks: list[dict] = []
    errors: list[str] = []
    invalid_by_drawing: dict[str, list[str]] = {}
    n_files = n_valid = 0
    slug_to_id = {d.slug: fid for fid, d in drawings.items()}

    def fail(fid: str | None, msg: str) -> None:
        errors.append(msg)
        if fid:
            invalid_by_drawing.setdefault(fid, []).append(msg)

    parsed: dict[Path, object] = {}
    for sub in JSON_DIRS:
        for p in sorted((out / sub).rglob("*.json")):
            n_files += 1
            rel = p.relative_to(out).as_posix()
            fid = slug_to_id.get(p.relative_to(out / sub).parts[0]) if len(p.relative_to(out / sub).parts) > 1 else None
            try:
                obj = _strict_load(p)
            except Exception as exc:
                fail(fid, f"{rel}: invalid JSON ({exc})")
                continue
            parsed[p] = obj
            kind = obj.get("kind") if isinstance(obj, dict) else None
            model = {"entity_chunk": Chunk, "texts": TextsFile, "drawing": DrawingDoc,
                     "project_graph": ProjectGraph}.get(kind)
            if model is not None:
                try:
                    model.model_validate(obj)
                except ValidationError as exc:
                    fail(fid, f"{rel}: schema violation: {str(exc)[:600]}")
                    continue
            n_valid += 1
    checks.append({"name": "json_files_parse_and_validate",
                   "status": "VERIFIED" if n_files == n_valid else "FAILED",
                   "expected": n_files, "found": n_valid, "detail": "; ".join(errors[:5])})

    # cross-file references per drawing
    dup_total = broken_total = orphan_total = link_total = 0
    for fid, d in drawings.items():
        jdir = out / "03_JSON" / d.slug
        doc_p = jdir / "drawing.json"
        doc = parsed.get(doc_p)
        if doc is None:
            fail(fid, f"{doc_p.relative_to(out).as_posix()}: missing or invalid")
            continue
        handles: set[str] = set()
        ids: set[str] = set()
        referenced = set()
        for ref in doc.get("chunks", []):
            cp = jdir / ref["file"]
            referenced.add(cp.resolve())
            ch = parsed.get(cp)
            if ch is None:
                broken_total += 1
                fail(fid, f"chunk {ref['file']} referenced but missing/invalid")
                continue
            if ch.get("entity_count") != ref["entity_count"]:
                broken_total += 1
                fail(fid, f"chunk {ref['file']}: index says {ref['entity_count']} entities, file has "
                          f"{ch.get('entity_count')}")
            for e in ch.get("entities", []):
                if e["id"] in ids:
                    dup_total += 1
                    fail(fid, f"duplicate entity id {e['id']}")
                ids.add(e["id"])
                handles.add(e["cad_fact"]["handle"])
                for a in e["cad_fact"].get("attributes") or []:
                    handles.add(a["handle"])
        for cp in (jdir / "chunks").glob("*.json") if (jdir / "chunks").is_dir() else []:
            if cp.resolve() not in referenced:
                orphan_total += 1
                fail(fid, f"orphan chunk file {cp.name} not referenced by drawing.json")
        tp = out / "04_TEXT" / d.slug / "texts.json"
        tx = parsed.get(tp)
        if tx is not None:
            tids = set()
            for t in tx.get("texts", []):
                if t["id"] in tids:
                    dup_total += 1
                    fail(fid, f"duplicate text id {t['id']}")
                tids.add(t["id"])
                h = t["source"].get("parent_handle") or t["source"]["handle"]
                if h not in handles and t.get("scope") != "table_cell":
                    broken_total += 1
                    fail(fid, f"text {t['id']} references handle {h} not present in entity chunks")
        outs = doc.get("outputs", {})
        for key in ("dxf", "texts", "quantities"):
            v = outs.get(key)
            if v and not (out / v).exists():
                link_total += 1
                fail(fid, f"output link {key} -> {v} does not exist")
        for p in outs.get("pdf", []):
            for k in ("pdf",):
                if p.get(k) and not (out / p[k]).exists():
                    link_total += 1
                    fail(fid, f"PDF link {p[k]} does not exist")
            if p.get("preview") and not (out / p["preview"]["png"]).exists():
                link_total += 1
                fail(fid, f"preview link {p['preview']['png']} does not exist")
    checks.append({"name": "no_duplicate_ids", "status": "VERIFIED" if not dup_total else "FAILED",
                   "expected": 0, "found": dup_total})
    checks.append({"name": "no_broken_references", "status": "VERIFIED" if not broken_total else "FAILED",
                   "expected": 0, "found": broken_total})
    checks.append({"name": "no_orphan_files", "status": "VERIFIED" if not orphan_total else "FAILED",
                   "expected": 0, "found": orphan_total})
    checks.append({"name": "output_links_valid", "status": "VERIFIED" if not link_total else "FAILED",
                   "expected": 0, "found": link_total})
    return {"files_checked": n_files, "files_valid": n_valid, "checks": checks, "errors": errors,
            "invalid_by_drawing": invalid_by_drawing}
