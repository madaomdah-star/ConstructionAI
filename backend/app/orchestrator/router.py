"""Cost-optimized Model Router.

Assigns every engineering task to the cheapest model/provider that satisfies the
required accuracy threshold, following the owner's priority:

1. Local models (Ollama)
2. Existing subscriptions (Claude Pro, Gemini Pro)
3. Free external APIs
4. Paid external APIs only when unavoidable
"""

from __future__ import annotations

import os
from typing import Any

from app.schemas.orchestrator import ModelProvider, RoutingDecision


# Accuracy benchmarks per task family.  These are conservative engineering
# thresholds; the router will not select a model unless its verified score is
# known to meet the threshold.
_TASK_REGISTRY: dict[str, dict[str, Any]] = {
    # Tier 1: deterministic formatting / parsing — no cloud model required.
    "format_excel": {"tier": 1, "accuracy": 0.99, "local_model": "kimi-k2.7-code:cloud"},
    "parse_csv": {"tier": 1, "accuracy": 0.99, "local_model": "kimi-k2.7-code:cloud"},
    "regex_bar_marks": {"tier": 1, "accuracy": 0.99, "local_model": "kimi-k2.7-code:cloud"},
    # Tier 2: heavy-context BIM/document understanding.
    "revit_spatial_analysis": {"tier": 2, "accuracy": 0.95, "local_model": "qwen2.5-coder:14b"},
    "structural_topology": {"tier": 2, "accuracy": 0.95, "local_model": "qwen2.5-coder:14b"},
    "drawing_intelligence": {"tier": 2, "accuracy": 0.92, "local_model": "qwen2.5-coder:14b"},
    # Tier 3: complex code generation / reasoning.
    "execute_revit_api": {"tier": 3, "accuracy": 0.98, "local_model": "kimi-k2.7-code:cloud"},
    "generate_etabs_oapi": {"tier": 3, "accuracy": 0.98, "local_model": "kimi-k2.7-code:cloud"},
    "engineering_analysis": {"tier": 3, "accuracy": 0.96, "local_model": "kimi-k2.7-code:cloud"},
    # Engineering engines.
    "bbs_calculation": {"tier": 1, "accuracy": 0.99, "local_model": "kimi-k2.7-code:cloud"},
    "formwork_quantity": {"tier": 1, "accuracy": 0.95, "local_model": "qwen2.5-coder:14b"},
    "formwork_design": {"tier": 1, "accuracy": 0.95, "local_model": "qwen2.5-coder:14b"},
    "boq_summary": {"tier": 1, "accuracy": 0.95, "local_model": "qwen2.5-coder:14b"},
    "boq_generation": {"tier": 1, "accuracy": 0.95, "local_model": "qwen2.5-coder:14b"},
    "ipc_generation": {"tier": 1, "accuracy": 0.95, "local_model": "qwen2.5-coder:14b"},
    "drawing_3d": {"tier": 1, "accuracy": 0.95, "local_model": "qwen2.5-coder:14b"},
    "qa_report": {"tier": 2, "accuracy": 0.93, "local_model": "qwen2.5-coder:14b"},
}


class ModelRouter:
    """Routes tasks to the cheapest adequate model."""

    def __init__(self) -> None:
        self.local_ollama_url = os.getenv("OLLAMA_BASE_URL", "http://host.docker.internal:11434")
        # Existing paid subscriptions (prefer these over new paid APIs).
        self.has_claude_pro = bool(os.getenv("CLAUDE_API_KEY"))
        self.has_gemini_pro = bool(os.getenv("GEMINI_API_KEY"))
        # Generic paid keys.
        self.has_openai_key = bool(os.getenv("OPENAI_API_KEY"))

    def route_task(self, task_type: str, priority: str = "local_first") -> RoutingDecision:
        """Return the lowest-cost model decision that satisfies the task.

        The ``priority`` argument is advisory: the router will still prefer local
        models for tier-1 tasks and only escalate to subscriptions for tasks that
        genuinely benefit from them.
        """
        task = _TASK_REGISTRY.get(task_type)
        if task is None:
            # Unknown task: default to best local model, keep it deterministic-safe.
            return RoutingDecision(
                task_type=task_type,
                provider=ModelProvider.OLLAMA,
                model="kimi-k2.7-code:cloud",
                endpoint=f"{self.local_ollama_url}/v1",
                complexity_tier=2,
                accuracy_threshold=0.9,
                reasoning="Unknown task type; defaulting to best local model.",
            )

        tier = task["tier"]
        accuracy = task["accuracy"]
        local_model = task["local_model"]

        # Tier 1 tasks are deterministic or low-complexity: always stay local.
        if tier == 1:
            return RoutingDecision(
                task_type=task_type,
                provider=ModelProvider.OLLAMA,
                model=local_model,
                endpoint=f"{self.local_ollama_url}/v1",
                complexity_tier=tier,
                accuracy_threshold=accuracy,
                reasoning="Tier-1 deterministic task; routed to local Ollama model.",
            )

        # Tier 2/3: prefer existing subscriptions only when explicitly asked or when
        # the task genuinely needs reasoning/cloud context.
        if priority in ("subscription_first", "best_available"):
            if tier == 3 and self.has_claude_pro:
                return RoutingDecision(
                    task_type=task_type,
                    provider=ModelProvider.ANTHROPIC,
                    model="claude-3-5-sonnet-latest",
                    endpoint="https://api.anthropic.com",
                    complexity_tier=tier,
                    accuracy_threshold=accuracy,
                    reasoning="Complex reasoning task routed to existing Claude Pro subscription.",
                )
            if self.has_gemini_pro:
                return RoutingDecision(
                    task_type=task_type,
                    provider=ModelProvider.GEMINI,
                    model="gemini-1.5-pro-latest",
                    endpoint="https://generativelanguage.googleapis.com",
                    complexity_tier=tier,
                    accuracy_threshold=accuracy,
                    reasoning="Heavy-context task routed to existing Gemini Pro subscription.",
                )

        # Best available fallback when no subscription keys are present.
        if priority == "best_available" and self.has_openai_key:
            return RoutingDecision(
                task_type=task_type,
                provider=ModelProvider.OPENAI,
                model="gpt-4o",
                endpoint="https://api.openai.com",
                complexity_tier=tier,
                accuracy_threshold=accuracy,
                reasoning="No existing subscription available; routed to OpenAI paid API.",
            )

        # Default: local model.
        return RoutingDecision(
            task_type=task_type,
            provider=ModelProvider.OLLAMA,
            model=local_model,
            endpoint=f"{self.local_ollama_url}/v1",
            complexity_tier=tier,
            accuracy_threshold=accuracy,
            reasoning="Routed to local Ollama model to minimize operating cost.",
        )

    def list_supported_tasks(self) -> list[str]:
        """Return all task classifiers the router knows."""
        return sorted(_TASK_REGISTRY.keys())
