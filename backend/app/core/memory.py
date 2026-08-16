"""Project Memory: structural context graph + vector component.

Project Memory stores two complementary representations:

* **Vector component** — embeddings of specifications, billing codes, standard
  notes and drawing text fragments.  A lightweight in-memory implementation is
  provided; swap ``_VectorStore`` for Pinecone, Chroma, etc. in production.
* **Graph component** — explicit topological relationships between structural
  elements (column → supports → beam, slab → rests on → beam, etc.).

Keeping the graph separate from the embeddings lets the platform answer
structural questions deterministically ("what does Column C1 support?") without
burning tokens on every query.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass
class StructuralElement:
    """A node in the structural context graph."""

    element_id: str
    element_type: str  # beam, column, slab, wall, footing, rebar_group, etc.
    name: str = ""
    properties: dict[str, Any] = field(default_factory=dict)


@dataclass
class Relationship:
    """An edge in the structural context graph."""

    source_id: str
    rel_type: str  # supports, connected_to, rests_on, hosts, etc.
    target_id: str
    properties: dict[str, Any] = field(default_factory=dict)


class _VectorStore:
    """Minimal in-memory stand-in for a vector database.

    Production deployments should replace this with Chroma, Pinecone, Weaviate,
    or another managed vector store.
    """

    def __init__(self) -> None:
        self._documents: list[dict[str, Any]] = []

    def add(self, text: str, metadata: dict[str, Any] | None = None) -> None:
        self._documents.append({"text": text, "metadata": metadata or {}})

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        """Naive keyword-rank search until a real embedder is wired in."""
        query_tokens = set(query.lower().split())
        scored = []
        for doc in self._documents:
            text_tokens = set(doc["text"].lower().split())
            score = len(query_tokens & text_tokens)
            if score:
                scored.append({**doc, "score": score})
        scored.sort(key=lambda d: d["score"], reverse=True)
        return scored[:top_k]


class ProjectMemory:
    """Graph + vector memory for a single engineering project."""

    def __init__(self, project_id: str) -> None:
        self.project_id = project_id
        self.elements: dict[str, StructuralElement] = {}
        self.relationships: list[Relationship] = []
        self.vector_store = _VectorStore()

    # ------------------------------------------------------------------ #
    # Graph API
    # ------------------------------------------------------------------ #
    def add_element(self, element: StructuralElement) -> None:
        self.elements[element.element_id] = element
        logger.debug("Added element %s (%s) to project %s", element.element_id, element.element_type, self.project_id)

    def add_relationship(self, relationship: Relationship) -> None:
        self.relationships.append(relationship)

    def get_element(self, element_id: str) -> StructuralElement | None:
        return self.elements.get(element_id)

    def get_neighbors(self, element_id: str, rel_type: str | None = None) -> list[Relationship]:
        """Return relationships where ``element_id`` is the source."""
        return [
            rel for rel in self.relationships
            if rel.source_id == element_id and (rel_type is None or rel.rel_type == rel_type)
        ]

    def get_supported_elements(self, element_id: str) -> list[str]:
        """Return IDs of elements supported by ``element_id`` (e.g. a column)."""
        return [rel.target_id for rel in self.get_neighbors(element_id, "supports")]

    # ------------------------------------------------------------------ #
    # Vector API
    # ------------------------------------------------------------------ #
    def add_document(self, text: str, metadata: dict[str, Any] | None = None) -> None:
        self.vector_store.add(text, metadata)

    def search_documents(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        return self.vector_store.search(query, top_k)

    # ------------------------------------------------------------------ #
    # Structural intelligence
    # ------------------------------------------------------------------ #
    def structural_summary(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "element_count": len(self.elements),
            "relationship_count": len(self.relationships),
            "documents": len(self.vector_store._documents),
            "type_counts": self._type_counts(),
        }

    def _type_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for element in self.elements.values():
            counts[element.element_type] = counts.get(element.element_type, 0) + 1
        return counts
