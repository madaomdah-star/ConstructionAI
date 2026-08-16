"""Request/response schemas for AI orchestration and model routing."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class TaskPriority(str, Enum):
    """Cost/accuracy priority for a task."""

    LOCAL_FIRST = "local_first"
    SUBSCRIPTION_FIRST = "subscription_first"
    BEST_AVAILABLE = "best_available"


class ModelProvider(str, Enum):
    """Supported AI provider families."""

    OLLAMA = "ollama"
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"
    OPENAI = "openai"
    DETERMINISTIC = "deterministic"


class OrchestratorTaskRequest(BaseModel):
    """A task to be routed and optionally executed by the AI Orchestrator."""

    task_type: str = Field(..., description="Engineering task classifier, e.g. bbs_calculation.")
    payload: dict[str, Any] = Field(default_factory=dict, description="Task-specific input data.")
    project_id: str | None = Field(default=None, description="Optional project context ID.")
    priority: TaskPriority = Field(
        default=TaskPriority.LOCAL_FIRST,
        description="Cost priority: local models first, subscriptions first, or best available.",
    )
    dry_run: bool = Field(
        default=False,
        description="When True, return the routing plan without invoking the model.",
    )


class RoutingDecision(BaseModel):
    """The model selected for a task."""

    task_type: str
    provider: ModelProvider
    model: str
    endpoint: str | None = None
    complexity_tier: int = Field(..., ge=1, le=3, description="1=deterministic, 3=complex reasoning.")
    accuracy_threshold: float = Field(..., ge=0.0, le=1.0)
    reasoning: str = ""


class OrchestratorTaskResponse(BaseModel):
    """Result of routing a task through the orchestrator."""

    task_type: str
    project_id: str | None
    routing: RoutingDecision
    payload: dict[str, Any]
    result: dict[str, Any] | None = None
    executed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
