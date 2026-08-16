"""Tests for Project Memory graph + vector store."""

from __future__ import annotations

import pytest

from app.core.memory import ProjectMemory, Relationship, StructuralElement


@pytest.fixture
def memory() -> ProjectMemory:
    return ProjectMemory(project_id="demo-001")


def test_add_and_retrieve_element(memory: ProjectMemory) -> None:
    col = StructuralElement(element_id="C1", element_type="column", name="Column C1")
    memory.add_element(col)
    assert memory.get_element("C1") == col


def test_graph_relationships(memory: ProjectMemory) -> None:
    memory.add_element(StructuralElement(element_id="C1", element_type="column"))
    memory.add_element(StructuralElement(element_id="B1", element_type="beam"))
    memory.add_relationship(Relationship(source_id="C1", rel_type="supports", target_id="B1"))

    supported = memory.get_supported_elements("C1")
    assert supported == ["B1"]


def test_vector_search(memory: ProjectMemory) -> None:
    memory.add_document("Concrete cover for columns is 40 mm.", {"topic": "cover"})
    memory.add_document("Beam stirrups spacing is 150 mm.", {"topic": "spacing"})
    results = memory.search_documents("concrete cover column", top_k=5)
    assert len(results) >= 1
    assert "cover" in results[0]["text"].lower()


def test_structural_summary(memory: ProjectMemory) -> None:
    memory.add_element(StructuralElement(element_id="C1", element_type="column"))
    memory.add_element(StructuralElement(element_id="C2", element_type="column"))
    memory.add_element(StructuralElement(element_id="B1", element_type="beam"))
    summary = memory.structural_summary()
    assert summary["element_count"] == 3
    assert summary["type_counts"]["column"] == 2
    assert summary["type_counts"]["beam"] == 1
