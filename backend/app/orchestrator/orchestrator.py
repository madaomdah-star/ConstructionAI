"""AI Orchestrator.

The orchestrator is the brain that accepts engineering tasks, uses the ModelRouter
to select the right AI provider, and dispatches to local engines/agents whenever
possible.  It is deliberately offline-first: external AI APIs are only invoked
when no local engine can handle the task.

The deterministic local handlers reuse the same hardened engines that power the
analysis pipeline (formwork, steel, BOQ, IPC, 3D drawings) so the chat surface
(Open WebUI) and the REST API stay numerically consistent — an LLM never computes
engineering weights/quantities directly.
"""

from __future__ import annotations

from app.core.logging import get_logger
from app.orchestrator.router import ModelRouter
from app.schemas.orchestrator import (
    OrchestratorTaskRequest,
    OrchestratorTaskResponse,
)

logger = get_logger(__name__)


class AIOrchestrator:
    """Coordinates tasks between AI models and deterministic engineering engines."""

    def __init__(self, router: ModelRouter | None = None) -> None:
        self.router = router or ModelRouter()

    async def execute(self, request: OrchestratorTaskRequest) -> OrchestratorTaskResponse:
        """Route a task and optionally run a local deterministic handler."""
        routing = self.router.route_task(request.task_type, request.priority.value)
        response = OrchestratorTaskResponse(
            task_type=request.task_type,
            project_id=request.project_id,
            routing=routing,
            payload=request.payload,
        )

        if request.dry_run:
            response.result = {"status": "dry_run", "note": "Routing plan returned only."}
            return response

        # Attempt local/deterministic execution first (engineering accuracy first).
        local_result = self._run_local_engine(request, routing)
        if local_result is not None:
            response.result = local_result
            logger.info(
                "Task '%s' executed locally for project '%s'",
                request.task_type,
                request.project_id,
            )
            return response

        # No local engine available; the caller is responsible for talking to the
        # selected external provider.  We return the routing plan so Open WebUI or
        # another frontend can complete the call.
        response.result = {
            "status": "routed",
            "provider": routing.provider.value,
            "model": routing.model,
            "endpoint": routing.endpoint,
            "note": "No local engine available; invoke the selected provider externally.",
        }
        logger.info(
            "Task '%s' routed to %s (%s) for project '%s'",
            request.task_type,
            routing.provider.value,
            routing.model,
            request.project_id,
        )
        return response

    def _run_local_engine(self, request: OrchestratorTaskRequest, routing) -> dict | None:
        """Run a deterministic, key-safe local handler if one exists.

        Returns ``None`` when the task should be handled by an external model.
        """
        task = request.task_type
        payload = request.payload

        if task == "bbs_calculation":
            # Validate presence of required variables; never let the LLM compute weight.
            diameter = float(payload.get("diameter_mm", 0))
            length = float(payload.get("length_m", 0))
            quantity = int(payload.get("quantity", 0))
            if diameter <= 0 or length <= 0 or quantity <= 0:
                return {"status": "error", "detail": "Missing valid diameter, length or quantity."}
            # d^2/162 * L * qty  (kg)
            weight = (diameter ** 2) / 162.0 * length * quantity
            return {
                "status": "ok",
                "formula": "d^2/162 * L * qty",
                "diameter_mm": diameter,
                "length_m": length,
                "quantity": quantity,
                "weight_kg": round(weight, 3),
            }

        if task == "formwork_quantity":
            # Simple surface-area based formwork (caller must supply dimensions).
            length = float(payload.get("length_m", 0))
            width = float(payload.get("width_m", 0))
            height = float(payload.get("height_m", 0))
            faces = int(payload.get("faces", 1))
            if length <= 0 or width <= 0 or height <= 0 or faces <= 0:
                return {"status": "error", "detail": "Missing valid dimensions."}
            contact_area = 2 * (length * height + width * height) * faces
            return {
                "status": "ok",
                "contact_area_m2": round(contact_area, 3),
                "faces": faces,
            }

        if task == "boq_summary":
            # Aggregate line items provided by the caller; no LLM math.
            items = payload.get("items", [])
            total = sum(float(item.get("quantity", 0)) * float(item.get("unit_rate", 0)) for item in items)
            return {
                "status": "ok",
                "line_items": len(items),
                "total_cost": round(total, 2),
                "currency": payload.get("currency", "USD"),
            }

        if task == "format_excel":
            # Deterministic marker: the model router should never need cloud for this.
            return {
                "status": "ok",
                "note": "Excel formatting is handled deterministically by the report engine.",
                "columns": payload.get("columns", []),
            }

        if task == "formwork_design":
            return self._formwork_design(payload)
        if task == "boq_generation":
            return self._boq_generation(payload)
        if task == "ipc_generation":
            return self._ipc_generation(payload)
        if task == "drawing_3d":
            return self._drawing_3d(payload)

        return None

    # ------------------------------------------------------------------ #
    # Hardened local engines (shared with the REST pipeline)
    # ------------------------------------------------------------------ #
    @staticmethod
    def _members_from_payload(payload: dict) -> list:
        """Build DetectedMember list from a chat-style payload."""
        from app.schemas.enums import MemberType
        from app.schemas.reinforcement import DetectedMember

        members = []
        for i, m in enumerate(payload.get("members", []), start=1):
            mtype = m.get("member_type", "unknown")
            try:
                mtype_enum = MemberType(mtype)
            except ValueError:
                mtype_enum = MemberType.UNKNOWN
            members.append(DetectedMember(
                member_id=m.get("member_id", f"m{i}"),
                member_type=mtype_enum,
                label=m.get("label"),
                span_length_mm=m.get("span_length_mm") or m.get("length_mm"),
                width_mm=m.get("width_mm"),
                depth_mm=m.get("depth_mm") or m.get("height_mm"),
            ))
        return members

    def _formwork_design(self, payload: dict) -> dict:
        from app.formwork.engine import FormworkEngine

        members = self._members_from_payload(payload)
        if not members:
            return {"status": "error", "detail": "No members supplied in payload."}
        wood, steel = FormworkEngine().run("orchestrator", members)
        return {
            "status": "ok",
            "wood_totals": wood.totals.model_dump(),
            "steel_totals": steel.totals.model_dump(),
            "member_count": len(members),
        }

    def _boq_generation(self, payload: dict) -> dict:
        from app.boq.engine import BOQEngine
        from app.formwork.engine import FormworkEngine
        from app.schemas.bbs import BarBendingSchedule

        members = self._members_from_payload(payload)
        if not members:
            return {"status": "error", "detail": "No members supplied in payload."}
        wood, steel = FormworkEngine().run("orchestrator", members)
        bbs = None
        if "bbs_items" in payload:
            from app.schemas.bbs import BBSItem
            items = [BBSItem(**it) for it in payload["bbs_items"]]
            bbs = BarBendingSchedule(job_id="orchestrator", items=items)
        boq = BOQEngine().generate("orchestrator", bbs=bbs, formwork=wood, steel_formwork=steel)
        return {
            "status": "ok",
            "rows": len(boq.rows),
            "grand_total": boq.grand_total,
            "categories": sorted({r.category for r in boq.rows}),
        }

    def _ipc_generation(self, payload: dict) -> dict:
        from datetime import date as _date

        from app.boq.engine import BOQEngine
        from app.boq.ipc_engine import IPCEngine
        from app.formwork.engine import FormworkEngine

        members = self._members_from_payload(payload)
        if not members:
            return {"status": "error", "detail": "No members supplied in payload."}
        wood, steel = FormworkEngine().run("orchestrator", members)
        boq = BOQEngine().generate("orchestrator", formwork=wood, steel_formwork=steel)
        try:
            cert = IPCEngine().generate(
                boq,
                certificate_number=int(payload.get("certificate_number", 1)),
                period_start=_date.fromisoformat(payload["period_start"]),
                period_end=_date.fromisoformat(payload["period_end"]),
                executed=payload.get("executed"),
                contractor=payload.get("contractor"),
                retention_percent=float(payload.get("retention_percent", 5.0)),
            )
        except (KeyError, ValueError) as exc:
            return {"status": "error", "detail": f"Invalid IPC payload: {exc}"}
        return {
            "status": "ok",
            "certificate_number": cert.certificate_number,
            "gross_work_done": cert.gross_work_done,
            "total_work_this_period": cert.total_work_this_period,
            "net_payable": cert.net_payable,
            "currency": cert.currency,
        }

    def _drawing_3d(self, payload: dict) -> dict:
        import tempfile
        from pathlib import Path

        from app.drawings.engine import DrawingsEngine
        from app.schemas.bbs import BarBendingSchedule, BBSItem

        members = self._members_from_payload(payload)
        if not members:
            return {"status": "error", "detail": "No members supplied in payload."}
        bbs = None
        if "bbs_items" in payload:
            items = [BBSItem(**it) for it in payload["bbs_items"]]
            bbs = BarBendingSchedule(job_id="orchestrator", items=items)
        subject = payload.get("subject", "combined")
        with tempfile.TemporaryDirectory() as tmp:
            from app.core.config import Settings
            settings = Settings(storage_root=tmp)
            export = DrawingsEngine(settings).generate("orchestrator", subject, members, bbs)
            bounds = export.bounds.model_dump()
        return {
            "status": "ok",
            "subject": subject,
            "note": "3D scene generated; use the REST /api/3d/{job_id} endpoint to fetch HTML/glTF for a real job.",
            "bounds_mm": bounds,
        }

    def supported_tasks(self) -> list[str]:
        """Return supported task classifiers."""
        return self.router.list_supported_tasks()
