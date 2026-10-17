"""Output package layout, chunked AI JSON and strict JSON writing.

AI_PROJECT/
  00_MANIFEST  01_DXF  02_PDF  03_JSON  04_TEXT  05_GEOMETRY  06_XREF
  07_SPATIAL_INDEX  08_QA  09_PREVIEWS  10_LOGS
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

SUBDIRS = ["00_MANIFEST", "01_DXF", "02_PDF", "03_JSON", "04_TEXT", "05_GEOMETRY", "06_XREF",
           "07_SPATIAL_INDEX", "08_QA", "09_PREVIEWS", "10_LOGS"]
DEFAULT_CHUNK = 5000


def make_dirs(out: Path) -> dict[str, Path]:
    d = {}
    for s in SUBDIRS:
        p = out / s
        p.mkdir(parents=True, exist_ok=True)
        d[s] = p
    return d


def slug_for(rel_path: str, taken: set[str]) -> str:
    """Readable, unique, filesystem-safe name from the relative path.

    Unicode letters (e.g. Arabic file names) are kept; separators and
    reserved characters are replaced."""
    stem = re.sub(r"\.(dwg|dxf)$", "", rel_path, flags=re.I)
    s = re.sub(r"[\\/]+", "__", stem)
    s = re.sub(r'[<>:"|?*\x00-\x1f]+', "_", s).strip(" .")
    s = s[:120] or "drawing"
    base, i = s, 2
    while s.lower() in taken:
        s = f"{base}_{i}"
        i += 1
    taken.add(s.lower())
    return s


def safe_name(s: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f\s]+', "_", s).strip("._")[:60] or "_"


class NonFiniteError(ValueError):
    pass


def _sanitize(o, path="$", bad: list | None = None):
    if isinstance(o, float):
        if not math.isfinite(o):
            if bad is not None:
                bad.append(path)
            return None
        return o
    if isinstance(o, dict):
        return {str(k): _sanitize(v, f"{path}.{k}", bad) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_sanitize(v, f"{path}[{i}]", bad) for i, v in enumerate(o)]
    if isinstance(o, Path):
        return str(o)
    if hasattr(o, "item") and callable(o.item):     # numpy scalar
        return _sanitize(o.item(), path, bad)
    return o


def write_json(path: Path, obj, indent: int | None = 1) -> list[str]:
    """Write strict JSON (no NaN/Infinity).  Non-finite numbers are replaced by
    null and their JSON paths returned so the caller can report them."""
    bad: list[str] = []
    clean = _sanitize(obj, bad=bad)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(clean, ensure_ascii=False, indent=indent, allow_nan=False))
        fh.flush()
        try:
            import os as _os
            _os.fsync(fh.fileno())
        except OSError:
            pass
    tmp.replace(path)
    return bad


def chunk_records(drawing_id: str, records: list[dict], max_per_chunk: int = DEFAULT_CHUNK
                  ) -> list[dict]:
    """Group by (layout, layer); split large groups spatially (by x then y)."""
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in records:
        f = r["cad_fact"]
        groups[(f["layout"], f["layer"] or "")].append(r)
    chunks = []
    for (layout, layer), recs in sorted(groups.items()):
        parts = [recs]
        if len(recs) > max_per_chunk:
            def key(r):
                bb = r["derived_geometry"].get("bbox")
                return ((bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2) if bb else (math.inf, math.inf)
            srt = sorted(recs, key=key)
            parts = [srt[i:i + max_per_chunk] for i in range(0, len(srt), max_per_chunk)]
        for n, part in enumerate(parts, start=1):
            bbs = [r["derived_geometry"]["bbox"] for r in part if r["derived_geometry"].get("bbox")]
            bbox = None
            if bbs:
                bbox = [min(b[0] for b in bbs), min(b[1] for b in bbs), min(b[2] for b in bbs),
                        max(b[3] for b in bbs), max(b[4] for b in bbs), max(b[5] for b in bbs)]
            cid = f"{safe_name(layout)}__{safe_name(layer)}__{n:03d}"
            chunks.append({
                "schema_version": "1.0", "kind": "entity_chunk", "drawing_id": drawing_id,
                "chunk_id": cid, "layout": layout, "layer": layer or None,
                "entity_count": len(part), "bbox": bbox,
                "type_counts": dict(Counter(r["cad_fact"]["type"] for r in part)),
                "entities": part,
            })
    return chunks


def read_back_count(path: Path) -> tuple[int, str | None]:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return len(d.get("entities", d.get("texts", []))), None
    except Exception as exc:
        return -1, repr(exc)
