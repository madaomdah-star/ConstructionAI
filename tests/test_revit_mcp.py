"""Tests for the Revit MCP connector."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.connectors.revit_mcp import RevitMCPConnector


@pytest.fixture
def connector() -> RevitMCPConnector:
    return RevitMCPConnector(mcp_url="http://localhost:8027")


def test_connector_uses_provided_url() -> None:
    connector = RevitMCPConnector(mcp_url="http://revit-host:8027")
    assert connector.mcp_endpoint == "http://revit-host:8027"


@pytest.mark.asyncio
async def test_get_model_elements(connector: RevitMCPConnector) -> None:
    mock_response = AsyncMock(spec=httpx.Response)
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "structural framing": 644,
        "structural columns": 606,
        "floors": 92,
        "walls": 138,
        "rebar": 0,
    }

    mock_client = AsyncMock(spec=httpx.AsyncClient)
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = False
    mock_client.post.return_value = mock_response

    with patch("app.connectors.revit_mcp.httpx.AsyncClient", return_value=mock_client):
        result = await connector.get_model_elements()
        assert result["structural framing"] == 644
        assert result["rebar"] == 0


@pytest.mark.asyncio
async def test_get_elements_uses_native_tool(connector: RevitMCPConnector) -> None:
    mock_response = AsyncMock(spec=httpx.Response)
    mock_response.status_code = 200
    mock_response.json.return_value = {"elements": [{"id": 1, "name": "B1"}]}

    mock_client = AsyncMock(spec=httpx.AsyncClient)
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = False
    mock_client.post.return_value = mock_response

    with patch("app.connectors.revit_mcp.httpx.AsyncClient", return_value=mock_client):
        result = await connector.get_elements("OST_StructuralFraming")
        assert result == [{"id": 1, "name": "B1"}]


@pytest.mark.asyncio
async def test_inject_rebar_logic(connector: RevitMCPConnector) -> None:
    mock_response = AsyncMock(spec=httpx.Response)
    mock_response.status_code = 200
    mock_response.json.return_value = {"status": "ok"}

    mock_client = AsyncMock(spec=httpx.AsyncClient)
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = False
    mock_client.post.return_value = mock_response

    with patch("app.connectors.revit_mcp.httpx.AsyncClient", return_value=mock_client):
        result = await connector.inject_rebar_logic("// code")
        assert result["status"] == "ok"


@pytest.mark.asyncio
async def test_connector_raises_on_connection_error(connector: RevitMCPConnector) -> None:
    mock_client = AsyncMock(spec=httpx.AsyncClient)
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = False
    mock_client.post.side_effect = httpx.ConnectError("refused")

    with patch("app.connectors.revit_mcp.httpx.AsyncClient", return_value=mock_client), pytest.raises(Exception):
        await connector.get_model_elements()
