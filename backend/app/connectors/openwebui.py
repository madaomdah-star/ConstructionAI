"""Open WebUI Pipe / Function connector.

This module is designed so the ``Pipe`` class can be copied directly into an
Open WebUI "Functions" folder.  It forwards chat requests to the ConstructionAI
backend orchestrator, letting Open WebUI act as the UI layer while the backend
acts as the engineering brain.
"""

from __future__ import annotations

import os
from typing import Any


class Pipe:
    """Open WebUI pipe that routes engineering prompts to ConstructionAI."""

    class Valves:
        """Configurable valves exposed by Open WebUI."""

        def __init__(self):
            self.BACKEND_URL = os.getenv("CONSTRUCTIONAI_BACKEND_URL", "http://host.docker.internal:8000")

    def __init__(self):
        self.valves = self.Valves()
        self.id = "constructionai"
        self.name = "ConstructionAI"

    def pipes(self) -> list[dict[str, Any]]:
        """Return available pipe identities."""
        return [{"id": self.id, "name": self.name}]

    async def pipe(self, body: dict[str, Any]) -> str | dict[str, Any]:
        """Handle an Open WebUI chat turn.

        ``body`` follows the Open WebUI chat-completion shape:
        ``{"messages": [{"role": "user", "content": "..."}], ...}``.
        We extract the latest user message and ask the backend orchestrator to
        classify and route the engineering task.
        """
        messages = body.get("messages", [])
        latest_user = ""
        for message in reversed(messages):
            if message.get("role") == "user":
                latest_user = str(message.get("content", ""))
                break

        if not latest_user:
            return "No user message found in the conversation."

        task_request = {
            "task_type": self._classify_task(latest_user),
            "payload": {"prompt": latest_user, "messages": messages},
            "priority": "local_first",
            "dry_run": False,
        }

        return await self._call_backend("/api/orchestrate", task_request)

    def _classify_task(self, prompt: str) -> str:
        """Map a free-text prompt to a known orchestrator task type."""
        prompt_lower = prompt.lower()
        if any(word in prompt_lower for word in ("rebar", "bar bending", "bbs", "schedule")):
            return "bbs_calculation"
        if any(word in prompt_lower for word in ("formwork", "shuttering", "props", "plywood")):
            return "formwork_quantity"
        if any(word in prompt_lower for word in ("boq", "bill of quantities", "cost", "quantity")):
            return "boq_summary"
        if any(word in prompt_lower for word in ("revit", "bim", "model", "structural framing")):
            return "revit_spatial_analysis"
        if any(word in prompt_lower for word in ("qa", "qc", "quality", "check")):
            return "qa_report"
        if any(word in prompt_lower for word in ("excel", "spreadsheet", "csv")):
            return "format_excel"
        return "engineering_analysis"

    async def _call_backend(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Post to the ConstructionAI backend."""
        import httpx  # Imported locally so the pipe can run inside Open WebUI.

        url = f"{self.valves.BACKEND_URL.rstrip('/')}{path}"
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(url, json=payload)
            response.raise_for_status()
            return response.json()


class OpenWebUIConnector:
    """Backend-side helper for forwarding messages to Open WebUI if needed."""

    def __init__(self, base_url: str | None = None) -> None:
        self.base_url = base_url or os.getenv("OPENWEBUI_BASE_URL", "http://localhost:8080")

    async def list_models(self) -> list[dict[str, Any]]:
        """List models exposed by the local Open WebUI instance."""
        import httpx

        async with httpx.AsyncClient() as client:
            response = await client.get(f"{self.base_url}/api/models")
            response.raise_for_status()
            return response.json()
