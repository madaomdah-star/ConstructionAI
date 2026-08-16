"""Tests for the AI Orchestrator."""

from __future__ import annotations

import pytest

from app.orchestrator import AIOrchestrator
from app.schemas.orchestrator import OrchestratorTaskRequest, TaskPriority


@pytest.fixture
def orchestrator(monkeypatch) -> AIOrchestrator:
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434")
    return AIOrchestrator()


@pytest.mark.asyncio
async def test_dry_run_returns_routing_plan(orchestrator: AIOrchestrator) -> None:
    request = OrchestratorTaskRequest(
        task_type="format_excel",
        payload={"columns": ["bar_mark", "diameter", "length"]},
        dry_run=True,
    )
    response = await orchestrator.execute(request)
    assert response.routing.provider.value == "ollama"
    assert response.result is not None
    assert response.result["status"] == "dry_run"


@pytest.mark.asyncio
async def test_bbs_calculation_executed_locally(orchestrator: AIOrchestrator) -> None:
    request = OrchestratorTaskRequest(
        task_type="bbs_calculation",
        payload={"diameter_mm": 16, "length_m": 4.5, "quantity": 10},
    )
    response = await orchestrator.execute(request)
    assert response.result is not None
    assert response.result["status"] == "ok"
    # 16^2 / 162 * 4.5 * 10 ≈ 71.111
    assert response.result["weight_kg"] == pytest.approx(71.111, rel=1e-3)


@pytest.mark.asyncio
async def test_bbs_calculation_rejects_missing_input(orchestrator: AIOrchestrator) -> None:
    request = OrchestratorTaskRequest(
        task_type="bbs_calculation",
        payload={"diameter_mm": 0, "length_m": 4.5, "quantity": 10},
    )
    response = await orchestrator.execute(request)
    assert response.result["status"] == "error"


@pytest.mark.asyncio
async def test_formwork_quantity_executed_locally(orchestrator: AIOrchestrator) -> None:
    request = OrchestratorTaskRequest(
        task_type="formwork_quantity",
        payload={"length_m": 5, "width_m": 0.3, "height_m": 0.6, "faces": 1},
    )
    response = await orchestrator.execute(request)
    assert response.result is not None
    assert response.result["status"] == "ok"
    # 2 * (5*0.6 + 0.3*0.6) = 6.36
    assert response.result["contact_area_m2"] == pytest.approx(6.36, rel=1e-3)


@pytest.mark.asyncio
async def test_boq_summary_executed_locally(orchestrator: AIOrchestrator) -> None:
    request = OrchestratorTaskRequest(
        task_type="boq_summary",
        payload={
            "currency": "EGP",
            "items": [
                {"quantity": 10, "unit_rate": 100},
                {"quantity": 5, "unit_rate": 200},
            ],
        },
    )
    response = await orchestrator.execute(request)
    assert response.result is not None
    assert response.result["status"] == "ok"
    assert response.result["total_cost"] == 2000
    assert response.result["currency"] == "EGP"


@pytest.mark.asyncio
async def test_unsupported_task_routes_externally(orchestrator: AIOrchestrator) -> None:
    request = OrchestratorTaskRequest(task_type="execute_revit_api", payload={"code": "//"})
    response = await orchestrator.execute(request)
    assert response.result is not None
    assert response.result["status"] == "routed"
    assert response.result["provider"] == "anthropic" or response.result["provider"] == "ollama"


# ---- New local engines wiring ----

_PAYLOAD = {
    "members": [
        {"member_id": "b1", "member_type": "beam", "label": "B1",
         "span_length_mm": 5000, "width_mm": 300, "depth_mm": 600},
        {"member_id": "w1", "member_type": "wall", "label": "W1",
         "span_length_mm": 6000, "width_mm": 200, "depth_mm": 3000},
    ],
}


@pytest.mark.asyncio
async def test_formwork_design_executes_locally(orchestrator: AIOrchestrator) -> None:
    response = await orchestrator.execute(
        OrchestratorTaskRequest(task_type="formwork_design", payload=_PAYLOAD)
    )
    assert response.result["status"] == "ok"
    assert response.result["wood_totals"]["contact_area_m2"] > 0
    assert response.result["steel_totals"]["tie_rods_count"] > 0


@pytest.mark.asyncio
async def test_boq_generation_executes_locally(orchestrator: AIOrchestrator) -> None:
    response = await orchestrator.execute(
        OrchestratorTaskRequest(task_type="boq_generation", payload=_PAYLOAD)
    )
    assert response.result["status"] == "ok"
    assert response.result["rows"] > 0
    assert response.result["grand_total"] > 0


@pytest.mark.asyncio
async def test_ipc_generation_executes_locally(orchestrator: AIOrchestrator) -> None:
    # First, get the BOQ rows to populate executed quantities on at least one row.
    boq_resp = await orchestrator.execute(
        OrchestratorTaskRequest(task_type="boq_generation", payload=_PAYLOAD)
    )
    assert boq_resp.result["status"] == "ok"
    executed = {"C-01": 4.5}  # one concrete row fully executed
    payload = {**_PAYLOAD, "period_start": "2026-01-01", "period_end": "2026-01-31",
               "contractor": "ABC", "certificate_number": 1, "executed": executed}
    response = await orchestrator.execute(
        OrchestratorTaskRequest(task_type="ipc_generation", payload=payload)
    )
    assert response.result["status"] == "ok"
    assert response.result["net_payable"] > 0
    assert response.result["currency"]


@pytest.mark.asyncio
async def test_drawing_3d_executes_locally(orchestrator: AIOrchestrator) -> None:
    response = await orchestrator.execute(
        OrchestratorTaskRequest(task_type="drawing_3d",
                                payload={**_PAYLOAD, "subject": "combined"})
    )
    assert response.result["status"] == "ok"
    assert response.result["bounds_mm"]["x_max"] >= response.result["bounds_mm"]["x_min"]


@pytest.mark.asyncio
async def test_formwork_design_rejects_missing_members(orchestrator: AIOrchestrator) -> None:
    response = await orchestrator.execute(
        OrchestratorTaskRequest(task_type="formwork_design", payload={})
    )
    assert response.result["status"] == "error"
