"""Formal JSON schemas (Pydantic v2) for every file in the AI package.

QUALITY GATE 8: every generated JSON file is re-read from disk and
validated against these models; cross-file checks (duplicate ids, broken
and orphan references) are done in :mod:`cad_ai.json_validate`.
"""
from __future__ import annotations

import math
from typing import Annotated, Any, Literal

from pydantic import (AfterValidator, BaseModel, ConfigDict, Field, field_validator,
                      model_validator)

SCHEMA_VERSION = "1.0"
Status = Literal["VERIFIED", "VERIFIED_WITH_WARNINGS", "INCOMPLETE", "FAILED", "REQUIRES_REVIEW",
                 "PENDING", "RUNNING"]


def _finite(v: float) -> float:
    if not math.isfinite(v):
        raise ValueError("non-finite number")
    return v


Finite = Annotated[float, AfterValidator(_finite)]
Point3 = Annotated[list[Finite], Field(min_length=3, max_length=3)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="allow", strict=False)


class Source(Strict):
    drawing_id: str = Field(min_length=1)
    drawing: str = Field(min_length=1)
    handle: str = Field(min_length=1)
    layer: str | None
    layout: str
    block: str | None = None


class BBox(Strict):
    pass


def _bbox(v: list[float] | None) -> list[float] | None:
    if v is None:
        return v
    if len(v) != 6:
        raise ValueError("bbox must have 6 values [xmin,ymin,zmin,xmax,ymax,zmax]")
    for x in v:
        _finite(x)
    if v[0] > v[3] or v[1] > v[4] or v[2] > v[5]:
        raise ValueError("bbox min greater than max")
    return v


class CadFact(Strict):
    handle: str = Field(min_length=1)
    type: str = Field(min_length=1)
    layer: str | None
    layout: str
    space: Literal["MODEL", "PAPER", "BLOCK"]
    block: str | None = None
    geometry: dict[str, Any]

    @field_validator("geometry")
    @classmethod
    def coords(cls, g: dict) -> dict:
        for k in ("start", "end", "center", "insert", "location", "defpoint", "major_axis"):
            if k in g and g[k] is not None:
                v = g[k]
                if not (isinstance(v, list) and len(v) == 3):
                    raise ValueError(f"geometry.{k} must be a 3-element coordinate array")
                for x in v:
                    if x is not None:
                        _finite(float(x))
        return g


class Derived(Strict):
    bbox: Annotated[list[float] | None, AfterValidator(_bbox)] = None
    length: Finite | None = None
    area: Finite | None = None
    radius: Finite | None = None


class EntityRecord(Strict):
    id: str = Field(min_length=3)
    cad_fact: CadFact
    derived_geometry: Derived
    support: Literal["SUPPORTED", "PARTIAL", "UNSUPPORTED"]
    flags: list[str]
    source: Source

    @model_validator(mode="after")
    def handle_consistent(self):
        if self.source.handle != self.cad_fact.handle:
            raise ValueError("source.handle != cad_fact.handle")
        return self


class Chunk(Strict):
    schema_version: Literal["1.0"]
    kind: Literal["entity_chunk"]
    drawing_id: str
    chunk_id: str
    layout: str
    layer: str | None
    entity_count: int = Field(ge=0)
    bbox: Annotated[list[float] | None, AfterValidator(_bbox)] = None
    entities: list[EntityRecord]

    @model_validator(mode="after")
    def count(self):
        if self.entity_count != len(self.entities):
            raise ValueError("entity_count does not match entities")
        return self


class TextIssue(Strict):
    code: str
    detail: str


class TextRecord(Strict):
    id: str
    raw_text: str
    clean_text: str
    entity_type: str
    scripts: list[str]
    issues: list[TextIssue]
    source: Source


class TextsFile(Strict):
    schema_version: Literal["1.0"]
    kind: Literal["texts"]
    drawing_id: str
    text_count: int = Field(ge=0)
    text_quality_score: Finite | None
    texts: list[TextRecord]

    @model_validator(mode="after")
    def count(self):
        if self.text_count != len(self.texts):
            raise ValueError("text_count does not match texts")
        return self


class ChunkRef(Strict):
    chunk_id: str
    file: str
    layout: str
    layer: str | None
    entity_count: int = Field(ge=0)
    type_counts: dict[str, int]
    bbox: Annotated[list[float] | None, AfterValidator(_bbox)] = None


class UnitInfo(Strict):
    unit: str
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    evidence: list[str]
    conflicts: list[str]


class DrawingDoc(Strict):
    schema_version: Literal["1.0"]
    kind: Literal["drawing"]
    drawing_id: str
    source: dict[str, Any]
    status: Status
    stage_status: dict[str, Status]
    cad_fact: dict[str, Any]
    derived: dict[str, Any]
    ai_inference: dict[str, Any]
    units: UnitInfo
    chunks: list[ChunkRef]
    outputs: dict[str, Any]
    completeness: dict[str, Any]
    findings: list[dict[str, Any]]

    @model_validator(mode="after")
    def unique_chunks(self):
        ids = [c.chunk_id for c in self.chunks]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate chunk ids")
        return self


class GraphNode(Strict):
    id: str
    kind: str


class GraphEdge(Strict):
    source: str
    target: str
    relation: str


class ProjectGraph(Strict):
    schema_version: Literal["1.0"]
    kind: Literal["project_graph"]
    nodes: list[GraphNode]
    edges: list[GraphEdge]

    @model_validator(mode="after")
    def refs(self):
        ids = [n.id for n in self.nodes]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate node ids")
        s = set(ids)
        bad = [f"{e.source}->{e.target}" for e in self.edges if e.source not in s or e.target not in s]
        if bad:
            raise ValueError(f"edges reference nonexistent nodes: {bad[:10]}")
        return self


class Readiness(Strict):
    overall_status: Status
    readiness: dict[str, Annotated[float, Field(ge=0.0, le=1.0)] | None]
    blocking_issues: list[Any]
    warnings: list[Any]


SCHEMAS: dict[str, type[BaseModel]] = {
    "entity_chunk": Chunk, "texts": TextsFile, "drawing": DrawingDoc,
    "project_graph": ProjectGraph,
}
