"""Tests for the Revit Agent semantic layer."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from app.agents.revit_agent import RevitAgent
from app.connectors.revit_mcp import RevitMCPConnector


@pytest.fixture
def mock_connector() -> AsyncMock:
    return AsyncMock(spec=RevitMCPConnector)


@pytest.fixture
def agent(mock_connector: AsyncMock) -> RevitAgent:
    return RevitAgent(connector=mock_connector)


@pytest.mark.asyncio
async def test_get_structural_summary(agent: RevitAgent, mock_connector: AsyncMock) -> None:
    mock_connector.get_model_elements.return_value = {
        "Structural Framing": 644,
        "Structural Columns": 606,
        "Floors": 92,
        "Walls": 138,
        "Rebar": 0,
    }
    summary = await agent.get_structural_summary()
    assert summary["structural_framing"] == 644
    assert summary["structural_columns"] == 606
    assert summary["rebar"] == 0


@pytest.mark.asyncio
async def test_get_structural_summary_normalizes_keys(agent: RevitAgent, mock_connector: AsyncMock) -> None:
    mock_connector.get_model_elements.return_value = {
        "structural framing": "644",
        "columns": 606,
    }
    summary = await agent.get_structural_summary()
    assert summary["structural_framing"] == 644
    assert summary["structural_columns"] == 606


@pytest.mark.asyncio
async def test_get_elements_by_category_native(agent: RevitAgent, mock_connector: AsyncMock) -> None:
    mock_connector.get_elements.return_value = [{"id": 1, "name": "B1"}]
    result = await agent.get_elements_by_category("OST_StructuralFraming")
    assert result == [{"id": 1, "name": "B1"}]


@pytest.mark.asyncio
async def test_get_elements_by_category_falls_back(agent: RevitAgent, mock_connector: AsyncMock) -> None:
    mock_connector.get_elements.side_effect = ConnectionError("no native tool")
    mock_connector.inject_rebar_logic.return_value = {"data": [{"id": 2}]}
    result = await agent.get_elements_by_category("CustomCategory")
    assert result == [{"id": 2}]


@pytest.mark.asyncio
async def test_healthcheck_ok(agent: RevitAgent, mock_connector: AsyncMock) -> None:
    mock_connector.get_model_elements.return_value = {"ok": True}
    result = await agent.healthcheck()
    assert result["ok"] is True


@pytest.mark.asyncio
async def test_healthcheck_failure(agent: RevitAgent, mock_connector: AsyncMock) -> None:
    mock_connector.get_model_elements.side_effect = ConnectionError("refused")
    result = await agent.healthcheck()
    assert result["ok"] is False
    assert "refused" in result["error"]
