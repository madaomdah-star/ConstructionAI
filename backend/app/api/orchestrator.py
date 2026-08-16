"""Orchestrator API routes exposed to Open WebUI and external callers."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.core.memory import ProjectMemory
from app.orchestrator import AIOrchestrator, ModelRouter
from app.schemas.orchestrator import (
    OrchestratorTaskRequest,
    OrchestratorTaskResponse,
)

router = APIRouter(tags=["orchestrator"])

_orchestrator = AIOrchestrator()
_router = ModelRouter()

# Simple in-memory project memory store (replace with persistent store later).
_memory_store: dict[str, ProjectMemory] = {}


def _get_memory(project_id: str) -> ProjectMemory:
    if project_id not in _memory_store:
        _memory_store[project_id] = ProjectMemory(project_id)
    return _memory_store[project_id]


@router.get("/tasks", response_model=list[str])
async def list_supported_tasks() -> list[str]:
    """Return all task classifiers the orchestrator can route."""
    return _router.list_supported_tasks()


@router.post("/orchestrate", response_model=OrchestratorTaskResponse)
async def orchestrate_task(request: OrchestratorTaskRequest) -> OrchestratorTaskResponse:
    """Route and optionally execute an engineering task.

    This is the primary integration point for Open WebUI: it receives a chat
    prompt that has already been classified as a task, selects a model, and runs
    local engines when possible.
    """
    if request.project_id:
        memory = _get_memory(request.project_id)
        memory.add_document(
            f"task:{request.task_type} payload:{request.payload}",
            {"task_type": request.task_type},
        )

    return await _orchestrator.execute(request)
