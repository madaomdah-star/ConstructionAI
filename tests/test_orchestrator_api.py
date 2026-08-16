"""Integration tests for the orchestrator API endpoints."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def test_list_supported_tasks(client: TestClient) -> None:
    response = client.get("/api/tasks")
    assert response.status_code == 200
    tasks = response.json()
    assert "bbs_calculation" in tasks
    assert "format_excel" in tasks


def test_orchestrate_bbs_calculation(client: TestClient) -> None:
    response = client.post(
        "/api/orchestrate",
        json={
            "task_type": "bbs_calculation",
            "payload": {"diameter_mm": 16, "length_m": 4.5, "quantity": 10},
            "dry_run": False,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["task_type"] == "bbs_calculation"
    assert data["result"]["status"] == "ok"
    assert data["result"]["weight_kg"] == pytest.approx(71.111, rel=1e-3)


def test_orchestrate_dry_run(client: TestClient) -> None:
    response = client.post(
        "/api/orchestrate",
        json={
            "task_type": "execute_revit_api",
            "payload": {"code": "//"},
            "dry_run": True,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["result"]["status"] == "dry_run"


def test_orchestrate_with_project_memory(client: TestClient) -> None:
    response = client.post(
        "/api/orchestrate",
        json={
            "task_type": "format_excel",
            "project_id": "proj-123",
            "payload": {"columns": ["mark", "qty"]},
            "dry_run": False,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["project_id"] == "proj-123"
    assert data["result"]["status"] == "ok"
