"""Revit Agent: semantic layer above the Autodesk Revit MCP Server.

The agent coordinates native MCP tools rather than duplicating them, and only
falls back to ``execute_revit_code`` when a native tool is insufficient.
"""

from __future__ import annotations

from typing import Any

from app.connectors.revit_mcp import RevitMCPConnector
from app.core.logging import get_logger

logger = get_logger(__name__)


class RevitAgent:
    """High-level assistant for Revit-driven structural engineering workflows."""

    def __init__(self, connector: RevitMCPConnector | None = None) -> None:
        self.connector = connector or RevitMCPConnector()

    async def healthcheck(self) -> dict[str, Any]:
        """Check connectivity to the Revit MCP server."""
        try:
            info = await self.connector.get_model_elements()
            return {"ok": True, "model": info}
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Revit MCP healthcheck failed: %s", exc)
            return {"ok": False, "error": str(exc)}

    async def get_structural_summary(self) -> dict[str, Any]:
        """Return a normalized structural summary from the active Revit document."""
        info = await self.connector.get_model_elements()
        # The connector currently returns the raw Model Information payload.
        # Normalize common structural categories regardless of key casing.
        raw = {k.lower(): v for k, v in info.items()} if isinstance(info, dict) else {}
        return {
            "structural_framing": self._int_from_keys(raw, ["structural framing", "beams", "girders"]),
            "structural_columns": self._int_from_keys(raw, ["structural columns", "columns"]),
            "floors": self._int_from_keys(raw, ["floors", "slabs", "floor"]),
            "walls": self._int_from_keys(raw, ["walls", "wall"]),
            "rebar": self._int_from_keys(raw, ["rebar", "reinforcement", "rebars"]),
            "source": "revit_mcp_model_information",
        }

    async def get_elements_by_category(self, category: str) -> list[dict[str, Any]]:
        """Fetch element data for a known Revit category.

        Falls back to executing a small Revit API snippet when no native MCP
        tool exists for the requested category.
        """
        try:
            return await self.connector.get_elements(category)
        except Exception as exc:  # pragma: no cover - fallback path
            logger.info("Native category query failed for '%s', falling back to API code: %s", category, exc)
            code = self._build_category_query_snippet(category)
            result = await self.connector.inject_rebar_logic(code)
            if isinstance(result, list):
                return result
            return result.get("data", [])

    async def execute_revit_api_code(self, csharp_code: str) -> dict[str, Any]:
        """Execute raw Revit API C# code safely through the MCP server."""
        if "Transaction" not in csharp_code:
            logger.warning("execute_revit_api_code invoked without an explicit Transaction block.")
        return await self.connector.inject_rebar_logic(csharp_code)

    async def inject_rebar_from_schedule(
        self,
        bar_diameter_mm: float,
        cutting_length_m: float,
        quantity: int,
        host_element_id: int,
    ) -> dict[str, Any]:
        """Procedurally create Revit rebar using execute_revit_code.

        This is the fallback path when the active model contains zero reinforcement.
        """
        code = self._build_rebar_creation_snippet(
            bar_diameter_mm=bar_diameter_mm,
            cutting_length_m=cutting_length_m,
            quantity=quantity,
            host_element_id=host_element_id,
        )
        return await self.connector.inject_rebar_logic(code)

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #
    @staticmethod
    def _int_from_keys(data: dict[str, Any], keys: list[str]) -> int:
        for key in keys:
            value = data.get(key)
            if value is None:
                continue
            try:
                return int(float(str(value).replace(",", "")))
            except ValueError:
                continue
        return 0

    @staticmethod
    def _build_category_query_snippet(category: str) -> str:
        return f"""
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;

var doc = commandData.Application.ActiveUIDocument.Document;
var collector = new FilteredElementCollector(doc)
    .OfCategory(BuiltInCategory.{category})
    .WhereElementIsNotElementType();

var result = collector.Select(e => new {{
    id = e.Id.Value,
    name = e.Name,
    category = e.Category?.Name
}}).ToList();

return result;
""".strip()

    @staticmethod
    def _build_rebar_creation_snippet(
        bar_diameter_mm: float,
        cutting_length_m: float,
        quantity: int,
        host_element_id: int,
    ) -> str:
        return f"""
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Structure;

var doc = commandData.Application.ActiveUIDocument.Document;
var host = doc.GetElement(new ElementId({host_element_id}));
if (host == null) return "Host element not found";

using (Transaction tx = new Transaction(doc, "Create Rebar"))
{{
    tx.Start();
    RebarBarType barType = new FilteredElementCollector(doc)
        .OfClass(typeof(RebarBarType))
        .Cast<RebarBarType>()
        .OrderBy(bt => bt.BarDiameter)
        .FirstOrDefault(bt => bt.BarDiameter >= {bar_diameter_mm / 1000.0});

    if (barType == null)
    {{
        tx.RollBack();
        return "No suitable RebarBarType found";
    }}

    var rebar = Rebar.CreateFromCurves(
        doc,
        RebarStyle.Standard,
        barType,
        null,
        null,
        host,
        XYZ.BasisZ,
        new List<Curve> {{ Line.CreateBound(XYZ.Zero, XYZ.BasisX * {cutting_length_m}) }},
        RebarHookOrientation.Left,
        RebarHookOrientation.Right,
        true,
        true
    );

    rebar.LookupParameter("Quantity")?.Set({quantity});
    tx.Commit();
}}

return "Created rebar";
""".strip()
