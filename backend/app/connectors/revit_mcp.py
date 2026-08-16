"""Autodesk Revit MCP Server connector.

Talks to the host-bound Revit MCP Server (Windows) from inside the Linux Docker
container via ``host.docker.internal``.
"""

from __future__ import annotations

import os
from typing import Any

import httpx


class RevitMCPConnector:
    """Low-level client for the Revit MCP HTTP surface."""

    def __init__(self, mcp_url: str | None = None) -> None:
        self.mcp_endpoint = mcp_url or os.getenv("REVIT_MCP_URL", "http://host.docker.internal:8027")

    async def call_tool(self, tool_name: str, payload: dict[str, Any] | None = None) -> Any:
        """Call any named MCP tool by posting to the tools endpoint."""
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{self.mcp_endpoint}/tools/{tool_name}",
                json=payload or {},
                timeout=60.0,
            )
            response.raise_for_status()
            return response.json()

    async def get_model_elements(self) -> dict[str, Any]:
        """Fetch total quantities directly from the active Revit document via MCP."""
        return await self.call_tool("model_information")

    async def get_elements(self, category: str) -> list[dict[str, Any]]:
        """Query Revit elements for a given category.

        The native MCP server may or may not expose a category query tool.  This
        method attempts a standard query and falls back to ``execute_revit_code``
        if no native tool is available.
        """
        try:
            result = await self.call_tool("get_elements", {"category": category})
            if isinstance(result, list):
                return result
            return result.get("elements", []) if isinstance(result, dict) else []
        except (httpx.HTTPStatusError, httpx.ConnectError) as exc:
            raise ConnectionError(
                f"Failed to query Revit elements for '{category}': {exc}"
            ) from exc

    async def inject_rebar_logic(self, csharp_code: str) -> dict[str, Any]:
        """Use the advanced execute_revit_code tool when standard tools fail."""
        return await self.call_tool("execute_revit_code", {"code": csharp_code})

    async def health(self) -> dict[str, Any]:
        """Lightweight connectivity probe."""
        return await self.call_tool("health")
