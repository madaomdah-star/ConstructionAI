"""PHASE 13 - Spatial index (R-tree, persisted) and spatial queries.

Per drawing an on-disk R-tree (``<name>.idx/.dat``) maps entity bounding
boxes to compact ids; ``<name>_entities.json`` maps ids back to handle,
type, layer, layout and chunk file, so an AI can query an area without
reading the whole drawing.  Model space and each paper layout are separate
coordinate systems and are indexed with a layout id dimension.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from rtree import index as rindex

TEXT_TYPES = {"TEXT", "MTEXT", "ATTRIB", "ATTDEF", "MULTILEADER"}
DIM_TYPES = {"DIMENSION", "ARC_DIMENSION", "LARGE_RADIAL_DIMENSION", "LEADER"}


def _props() -> rindex.Property:
    p = rindex.Property()
    p.dimension = 3            # x, y, layout-id (z slot carries the layout)
    p.overwrite = True
    return p


class SpatialIndex:
    def __init__(self, base: Path, entries: list[dict], layouts: list[str], idx: rindex.Index):
        self.base = base
        self.entries = entries
        self.layouts = layouts
        self.idx = idx

    # ---------------------------------------------------------------- build
    @staticmethod
    def _rtree_base(base: Path) -> Path:
        try:
            str(base).encode("ascii")
            return base
        except UnicodeEncodeError:
            h = hashlib.sha1(str(base).encode("utf-8")).hexdigest()[:12]
            safe = base.parent / f"rt_{h}"
            # keep mapping so load can find it
            mapping = base.parent / f"{base.name}_rtree_base.json"
            try:
                mapping.write_text(json.dumps({"rtree_base": safe.name}), encoding="utf-8")
            except OSError:
                pass
            return safe

    @classmethod
    def build(cls, base: Path, records: list[dict], chunk_of: dict[str, str]) -> "SpatialIndex":
        rtree_base = cls._rtree_base(base)
        base.parent.mkdir(parents=True, exist_ok=True)
        for ext in (".idx", ".dat"):
            pa = rtree_base.with_suffix(ext)
            pb = base.with_suffix(ext)
            for q in (pa, pb):
                if q.exists():
                    try:
                        q.unlink()
                    except OSError:
                        pass
        layouts: list[str] = []
        entries: list[dict] = []

        def gen():
            for r in records:
                bb = r["derived_geometry"].get("bbox")
                if not bb or not all(math.isfinite(v) for v in bb):
                    continue
                f = r["cad_fact"]
                lay = f["layout"]
                if lay not in layouts:
                    layouts.append(lay)
                li = layouts.index(lay)
                eid = len(entries)
                entries.append({"id": eid, "handle": f["handle"], "type": f["type"],
                                "layer": f["layer"], "layout": lay, "bbox": bb[:2] + bb[3:5],
                                "chunk": chunk_of.get(f["handle"])})
                yield (eid, (bb[0], bb[1], li, bb[3], bb[4], li), None)

        items = list(gen())
        # the bulk loader rejects an empty stream; an empty index is still valid
        idx = (rindex.Index(str(rtree_base), items, properties=_props()) if items
               else rindex.Index(str(rtree_base), properties=_props()))
        idx.flush()
        try:
            idx.close()
        except Exception:
            pass
        idx = rindex.Index(str(rtree_base), properties=_props())
        (base.parent / f"{base.name}_entities.json").write_text(
            json.dumps({"layouts": layouts, "entries": entries}, ensure_ascii=False),
            encoding="utf-8")
        return cls(base, entries, layouts, idx)

    @classmethod
    def load(cls, base: Path) -> "SpatialIndex":
        meta = json.loads((base.parent / f"{base.name}_entities.json").read_text(encoding="utf-8"))
        mapping = base.parent / f"{base.name}_rtree_base.json"
        rtree_base = base
        if mapping.is_file():
            try:
                j = json.loads(mapping.read_text(encoding="utf-8"))
                rtree_base = base.parent / j.get("rtree_base", base.name)
            except Exception:
                pass
        else:
            # legacy fallback: check mojibake-named files (non-utf8 bytes mis-decoded)
            try:
                for cand in base.parent.glob("*.idx"):
                    pass
            except Exception:
                pass
        idx = rindex.Index(str(rtree_base), properties=_props())
        return cls(base, meta["entries"], meta["layouts"], idx)

    def close(self) -> None:
        self.idx.close()

    # -------------------------------------------------------------- queries
    def _li(self, layout: str) -> int | None:
        return self.layouts.index(layout) if layout in self.layouts else None

    def in_bbox(self, x0: float, y0: float, x1: float, y1: float, layout: str = "Model",
                types: set[str] | None = None, contained: bool = False) -> list[dict]:
        li = self._li(layout)
        if li is None:
            return []
        out = []
        for i in self.idx.intersection((x0, y0, li, x1, y1, li)):
            e = self.entries[i]
            if types and e["type"] not in types:
                continue
            if contained:
                b = e["bbox"]
                if not (b[0] >= x0 and b[1] >= y0 and b[2] <= x1 and b[3] <= y1):
                    continue
            out.append(e)
        return out

    def nearest(self, x: float, y: float, layout: str = "Model", k: int = 1,
                types: set[str] | None = None, exclude: set[str] | None = None) -> list[dict]:
        li = self._li(layout)
        if li is None:
            return []
        out = []
        # over-fetch then filter by type
        for i in self.idx.nearest((x, y, li, x, y, li), num_results=max(k * 20, 50)):
            e = self.entries[i]
            if e["layout"] != layout:
                continue
            if types and e["type"] not in types:
                continue
            if exclude and e["handle"] in exclude:
                continue
            out.append(e)
            if len(out) >= k:
                break
        return out

    def entry(self, handle: str) -> dict | None:
        for e in self.entries:
            if e["handle"] == handle:
                return e
        return None

    def text_nearest_entity(self, handle: str, k: int = 1) -> list[dict]:
        e = self.entry(handle)
        if not e:
            return []
        b = e["bbox"]
        return self.nearest((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, e["layout"], k, TEXT_TYPES, {handle})

    def dimensions_near(self, handle: str, margin: float) -> list[dict]:
        e = self.entry(handle)
        if not e:
            return []
        b = e["bbox"]
        return self.in_bbox(b[0] - margin, b[1] - margin, b[2] + margin, b[3] + margin,
                            e["layout"], DIM_TYPES)

    def blocks_in_area(self, x0: float, y0: float, x1: float, y1: float,
                       layout: str = "Model") -> list[dict]:
        return self.in_bbox(x0, y0, x1, y1, layout, {"INSERT"})
