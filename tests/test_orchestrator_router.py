"""Tests for the cost-optimized Model Router."""

from __future__ import annotations

import pytest

from app.orchestrator.router import ModelRouter
from app.schemas.orchestrator import ModelProvider


@pytest.fixture
def router(monkeypatch) -> ModelRouter:
    """A router with all external API keys cleared to force local-first routing."""
    monkeypatch.delenv("CLAUDE_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434")
    return ModelRouter()


def test_tier_one_routes_to_ollama(router: ModelRouter) -> None:
    decision = router.route_task("format_excel")
    assert decision.provider == ModelProvider.OLLAMA
    assert "kimi" in decision.model
    assert decision.complexity_tier == 1


def test_unknown_task_defaults_to_local(router: ModelRouter) -> None:
    decision = router.route_task("some_random_task")
    assert decision.provider == ModelProvider.OLLAMA
    assert decision.complexity_tier == 2


def test_subscription_priority_uses_gemini_for_heavy_context(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    monkeypatch.delenv("CLAUDE_API_KEY", raising=False)
    router = ModelRouter()
    decision = router.route_task("revit_spatial_analysis", priority="subscription_first")
    assert decision.provider == ModelProvider.GEMINI
    assert "gemini" in decision.model


def test_subscription_priority_prefers_claude_for_code_gen(monkeypatch) -> None:
    monkeypatch.setenv("CLAUDE_API_KEY", "fake-key")
    router = ModelRouter()
    decision = router.route_task("execute_revit_api", priority="subscription_first")
    assert decision.provider == ModelProvider.ANTHROPIC
    assert "claude" in decision.model


def test_best_available_opensai_when_no_subscriptions(monkeypatch) -> None:
    monkeypatch.delenv("CLAUDE_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "fake-key")
    router = ModelRouter()
    decision = router.route_task("engineering_analysis", priority="best_available")
    assert decision.provider == ModelProvider.OPENAI
    assert decision.model == "gpt-4o"


def test_list_supported_tasks(router: ModelRouter) -> None:
    tasks = router.list_supported_tasks()
    assert "bbs_calculation" in tasks
    assert "format_excel" in tasks
